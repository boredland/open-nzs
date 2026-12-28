"""Download address books listed in catalog/address_books*.csv, politely.

Usage: python -I tools/fetch_address_books.py data/address_books [--first 1925] [--last 1965]
       [--host digital.wlb-stuttgart.de ...] [--limit 1] [--budget 60]

Takes, per book, the first of these that a site offers:
  text  the whole OCR text in one request (Goobi viewer sites)
  pages the OCR text page by page (METS or Kitodo sites with ALTO files)
  pdf   the whole book as PDF (SLUB Dresden, Freiburg, Potsdam, dLibra sites, direct links)
  scans the page images, joined to one PDF (where there is no text, or a sample of it is poor)

One request at a time per site, with the pause its robots.txt asks for (at least 3 s).
Paths that robots.txt forbids are skipped, and a site that refuses us, or checks for bots,
is left alone. Books of 1930-45 come first, one per town before the next year of any town.
Run it again to continue, also within a book; results are listed in index.jsonl.
Joining scans needs `pypdfium2`.
"""

import argparse
import csv
import gzip
import html
import json
import re
import resource
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import defaultdict
from pathlib import Path

AGENT = "kartei-tools/0.1"
MIN_FREE = 100 << 30  # never fill the disk
MAX_BOOK = 3 << 30
SCAN_WIDTH = 2600  # pixels; enough for Tesseract on a page of three columns
# DigiBib (CompGen) has no text and guards its page images with a bot check: leave it alone.
NO_BOTS = {"www.digibib.genealogy.net"}
# These mark every book "in copyright": use the text here, but do not publish it.
PRIVATE = {"opus4.kobv.de"}
BOT_CHECK = re.compile(r"not a bot|verifying (?:your )?browser|verify(?:ing)? your (?:browser|connection)|"
                       r"proof.of.work|pow-challenge|bot detection", re.I)
# Libraries whose own address follows from the URN.
URNS = [
    ("de:bsz:24-digibib-", "mets", "https://digital.wlb-stuttgart.de/mets/{urn}"),
    ("de:bsz:25-digilib-", "freiburg", "https://nbn-resolving.org/{urn}"),
    ("de:bsz:291-", "resolve", "https://digital.sulb.uni-saarland.de/viewer/resolver?urn={urn}"),
    ("de:kobv:11-", "resolve", "https://www.digi-hub.de/viewer/resolver?urn={urn}"),
    ("de:tuda-tudigit-", "mets", "https://nbn-resolving.org/{urn}"),
    ("de:kobv:186-opus4-", "page", "https://opus4.kobv.de/opus4-slbp/frontdoor/index/index/docId/{id}"),
    ("de:mob-364-", "kitodo", "https://digital.martin-opitz-bibliothek.de/resolver/{id}"),
]
# Polish libraries. Those of Danzig, Elbing, Thorn, Hirschberg, Grünberg, Posen, Stettin and Wroclaw check for bots.
DLIBRA = {"www.sbc.org.pl", "obc.opole.pl", "bibliotekacyfrowa.eu"}
KRAMERIUS = {"kramerius.kvkli.cz", "kramerius.knihovnakv.cz"}


class Refused(Exception):
    pass


class BotCheck(Refused):
    """Leave the whole site alone."""


class Site:
    """Robots rules and pacing for one host."""

    def __init__(self, host: str):
        self.host, self.rules, self.delay, self.last = host, [], 3.0, 0.0
        self.lock = threading.Lock()  # some addresses are resolved by a host that several threads use
        try:
            with self._open(f"https://{host}/robots.txt") as r:
                if "html" not in r.headers.get("Content-Type", ""):
                    self._parse(r.read(200_000).decode(errors="replace"))
        except urllib.error.HTTPError as e:
            if e.code >= 500:
                raise OSError(f"robots.txt: {e.code}") from None  # try again in the next run
            if e.code != 404:
                raise Refused(f"robots.txt: {e.code}") from None

    def _parse(self, text: str) -> None:
        agents, in_rules, groups = [], False, defaultdict(list)
        for line in text.splitlines():
            key, _, value = line.split("#")[0].partition(":")
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                agents = ([] if in_rules else agents) + [value.lower()]
                in_rules = False
            elif key:
                in_rules = True
                for a in agents:
                    groups[a].append((key, value))
        for key, value in groups["*"]:
            if key == "crawl-delay":
                self.delay = max(self.delay, float(value))
            elif key in ("allow", "disallow") and value:
                pattern = re.escape(value).replace(r"\*", ".*").replace(r"\$", "$")
                self.rules.append((len(value), key == "allow", re.compile(pattern)))

    def allowed(self, url: str) -> bool:
        p = urllib.parse.urlsplit(url)
        path = p.path + ("?" + p.query if p.query else "")
        hits = [(n, ok) for n, ok, rx in self.rules if rx.match(path)]
        return max(hits)[1] if hits else True

    @staticmethod
    def _open(url: str):
        return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=120)

    def open(self, url: str):
        if not self.allowed(url):
            raise Refused("robots.txt")
        with self.lock:
            time.sleep(max(0, self.last + self.delay - time.time()))
            try:
                r = self._open(url)
            finally:
                self.last = time.time()
        if urllib.parse.urlsplit(r.url).hostname != self.host and not site(r.url).allowed(r.url):
            raise Refused("robots.txt of the target")
        return r


sites: dict[str, Site | Exception] = {}
locks: dict[str, threading.Lock] = defaultdict(threading.Lock)  # per host: a dead site must not hold up the others


def site(url: str) -> Site:
    host = urllib.parse.urlsplit(url).hostname
    with locks[host]:
        if host not in sites:
            try:
                sites[host] = Site(host)
            except (Refused, OSError) as e:
                sites[host] = e
    if isinstance(sites[host], Exception):
        raise sites[host]
    return sites[host]


def plan(link: str) -> tuple[str, str, str] | None:
    """(kind, id, url) for links we know how to use."""
    link = link.replace("ub-goobi-pr2.ub.uni-greifswald.de", "www.digitale-bibliothek-mv.de")
    p = urllib.parse.urlsplit(link)
    if p.hostname in NO_BOTS:
        return None
    if m := re.search(r"urn:nbn:([\w:.-]+)", urllib.parse.unquote(link)):
        for start, kind, url in URNS:
            if m[1].startswith(start):
                name = m[1][len(start):]
                if kind == "page":
                    name = name[:-1]  # a check digit
                return kind, name, url.format(urn="urn:nbn:" + m[1], id=name)
    if m := re.search(r"martin-opitz-bibliothek\.de/.*bookId=([\w-]+)", link):
        return "kitodo", m[1], f"https://digital.martin-opitz-bibliothek.de/resolver/{m[1]}"
    if p.fragment.endswith(".pdf"):  # our own name for an address that tells nothing
        return "pdf", p.fragment[:-4], link
    if m := re.search(r"/([^/]+)/([^/]+)\.pdf(?:/[\w-]+)?$", p.path, re.I):
        name = f"{m[1]}_{m[2]}" if p.hostname == "archive.org" else m[2]  # file names there repeat
        return "pdf", urllib.parse.unquote(name, errors="replace"), link
    if m := re.search(r"/([^/]+)/mets\.xml$|/content/([^/]+)/\2\.xml$", p.path):
        return "mets", m[1] or m[2], link
    if m := re.search(r"/([^/]+)/manifest/?$", p.path):
        return "iiif", m[1], link
    if p.hostname == "iip.bu.uni.wroc.pl" and (m := re.search(r"\bs=(\w+)", p.query)):
        return "iiif", m[1], f"https://glam.uwr.edu.pl/iiif/{m[1]}/manifest"
    if p.hostname in KRAMERIUS and (m := re.search(r"uuid:([\w-]{36})", p.path)):
        return "kramerius", m[1], f"https://{p.hostname}/search/api/client/v7.0/items/uuid:{m[1]}/info/structure"
    if p.hostname in DLIBRA and (m := re.search(r"\d+", p.path.partition("/publication")[2] or p.query)):
        return "page", m[0], link.replace("http:", "https:").split("?tab=")[0]
    if p.hostname == "digital.slub-dresden.de" and (m := re.fullmatch(r"/(id[\w-]+)/?", p.path)):
        return "slub", m[1], f"https://{p.hostname}/{m[1]}"
    if m := re.match(r"/viewer/image/+(?:image/)?([\w.-]{4,})", p.path):
        return "goobi", m[1], f"https://{p.hostname}/viewer/api/v1/records/{m[1]}/plaintext/"
    if p.path == "/viewer/resolver" and p.query:
        return "resolve", re.sub(r"\W+", "_", p.query), f"https://{p.hostname}{p.path}?{p.query}"
    return None


def save(r, path: Path, zipped: bool) -> int:
    if shutil.disk_usage(path.parent).free < MIN_FREE:
        raise SystemExit("disk space is getting low")
    tmp, size = path.with_suffix(".part"), 0
    want = int(r.headers.get("Content-Length") or 0)
    if want > MAX_BOOK:
        raise ValueError("larger than 3 GB")
    with (gzip.open if zipped else open)(tmp, "wb") as f:
        while chunk := r.read(1 << 20):
            size += len(chunk)
            if size > MAX_BOOK:
                raise ValueError("larger than 3 GB")
            f.write(chunk)
    if want and not r.headers.get("Content-Encoding") and size != want:
        raise OSError("download incomplete")
    if size < 2000:
        tmp.unlink()
        return 0
    tmp.replace(path)
    return size


def unzip(r, path: Path) -> int:
    """A ZIP with one text per page, joined in page order. Only read, never unpacked to disk."""
    tmp = path.with_suffix(".zip")
    if not save(r, tmp, False):
        return 0
    size = 0
    with zipfile.ZipFile(tmp) as z, gzip.open(path.with_suffix(".part"), "wb") as f:
        names = sorted(n for n in z.namelist() if n.endswith(".txt"))
        if sum(z.getinfo(n).file_size for n in names) > MAX_BOOK:
            raise ValueError("larger than 3 GB")
        for n in names:
            size += f.write(f"=== page {Path(n).stem.lstrip('0')} ===\n".encode() + z.read(n) + b"\n\n")
    tmp.unlink()
    path.with_suffix(".part").replace(path)
    return size


def read(url: str) -> tuple[str, str]:
    """A page's text and its final address."""
    with site(url).open(url) as r:
        text = r.read(20_000_000).decode(errors="replace")
        if "html" in r.headers.get("Content-Type", "") and BOT_CHECK.search(text[:20_000]):
            raise BotCheck("bot check")
        return text, r.url


def alto(xml: str) -> str:
    """The lines of an ALTO file, with a blank line between blocks."""
    blocks = re.split(r"<(?:\w+:)?TextBlock\b", xml)
    lines = [[" ".join(html.unescape(w) for w in re.findall(r"<(?:\w+:)?String\b[^>]*?\bCONTENT=\"([^\"]*)\"", line))
              for line in re.split(r"<(?:\w+:)?TextLine\b", block)[1:]] for block in blocks]
    return "\n\n".join("\n".join(b) for b in lines if b)


def mets_pages(xml: str) -> tuple[str, list[str]]:
    """The addresses of the text files, or without those of the scans."""
    groups = {m[1]: re.findall(r"xlink:href=\"([^\"]+)\"", m[2]) for m in
              re.finditer(r"<(?:\w+:)?fileGrp\b[^>]*\bUSE=\"(\w+)\"[^>]*>(.*?)</(?:\w+:)?fileGrp>", xml, re.S)}
    kind = "FULLTEXT" if groups.get("FULLTEXT") else "MAX" if groups.get("MAX") else "DEFAULT"
    return "text" if kind == "FULLTEXT" else "scans", [html.unescape(u) for u in groups.get(kind, [])]


def iiif_pages(manifest: str) -> list[str]:
    pages = []
    for c in json.loads(manifest)["sequences"][0]["canvases"]:
        image = c["images"][0]["resource"]
        service = image.get("service")
        size = f"{SCAN_WIDTH}," if c["width"] > SCAN_WIDTH else "full"
        pages.append(f"{service['@id'].rstrip('/')}/full/{size}/0/default.jpg" if service else image["@id"])
    return pages


def kitodo_pages(page: str) -> tuple[list[str], list[str]]:
    """Addresses of the texts and of the scans. The viewer names those of one page, and previews of all."""
    page = html.unescape(page.replace("\\/", "/"))
    shown = [re.search(rf"https://[^\"\s]+use={use}&url=[^\"\s]+", page) for use in ("fulltext", "default")]
    preview = r"use=thumbnails&url=[^\"\s]*%2F(?:[\w.-]+?%252F)?([\w.-]+?)\.(?:jpg|tif)%2F"
    names = list(dict.fromkeys(re.findall(preview, page)))
    if not all(shown) or not names or "Open Access" not in page:
        return [], []
    return tuple([m[0].replace(names[0], n) for n in names] if names[0] in m[0] else [] for m in shown)


def poor(text: str) -> bool:
    """Fraktur that the library read as roman type: "ftraße", "Jakobjtr." """
    good = len(re.findall(r"str\.|stra(?:ß|ss)e|meister", text, re.I))
    return good < 10 or len(re.findall(r"[fji]tr\.|[fj]tra|mei[jf]t|[fj]chaf", text)) > good / 10


def by_page(kind: str, pages: list[str], path: Path, only: set[int] | None = None) -> int | str:
    """Fetch page by page into a folder beside the book, so that a later run can continue, then join.
    With `only`, fetch these pages and return their text."""
    parts = path.with_suffix(".pages")
    parts.mkdir(exist_ok=True)
    ext, missing = "txt" if kind == "text" else "jpg", 0
    for n, url in enumerate(pages, 1):
        if only and n not in only:
            continue
        part = parts / f"{n:05}.{ext}"
        if part.exists():
            missing += not part.stat().st_size
            continue
        if shutil.disk_usage(parts).free < MIN_FREE:
            raise SystemExit("disk space is getting low")
        for attempt in range(3):
            try:
                with site(url).open(url) as r:
                    data, form = r.read(100 << 20), r.headers.get("Content-Type", "")
                break
            except urllib.error.HTTPError as e:
                if e.code not in (404, 500):
                    raise
                data, form = b"", ""  # a page without text or scan
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(30)
        if "html" in form:
            if BOT_CHECK.search(data[:20_000].decode(errors="replace")):
                raise BotCheck("bot check")
            raise ValueError("a web page instead of a book page")
        if kind == "scans" and data and not data.startswith(b"\xff\xd8"):
            raise ValueError("not a JPEG")
        if kind == "text" and data:
            data = alto(data.decode(errors="replace")).encode() or b"\n"
        missing += not data
        if missing > 20 and missing > n / 5:
            raise ValueError(f"{missing} of {n} pages missing")
        part.with_suffix(".tmp").write_bytes(data)
        part.with_suffix(".tmp").replace(part)
    if only:
        return "\n".join((parts / f"{n:05}.{ext}").read_text() for n in only)
    files = [parts / f"{n:05}.{ext}" for n in range(1, len(pages) + 1)]
    tmp = path.with_suffix(".part")
    if kind == "text":
        with gzip.open(tmp, "wb") as f:
            size = sum(f.write(f"=== page {n} ===\n{p.read_text()}\n\n".encode()) for n, p in enumerate(files, 1))
    else:
        scans_to_pdf(files, tmp)
        size = tmp.stat().st_size
    tmp.replace(path)
    shutil.rmtree(parts)
    return size


def scans_to_pdf(files: list[Path], out: Path) -> None:
    """One page per scan, with the JPEG data unchanged."""
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument.new()
    for f in files:
        if not f.stat().st_size:
            pdf.new_page(595, 842)  # keeps the page numbers right
            continue
        img = pdfium.PdfImage.new(pdf)
        img.load_jpeg(f)
        w, h = (x * 72 / 300 for x in img.get_px_size())
        img.set_matrix(pdfium.PdfMatrix().scale(w, h))
        page = pdf.new_page(w, h)
        page.insert_obj(img)
        page.gen_content()
    pdf.save(out)


def find_pdf(page: str) -> str | None:
    """The PDF that a book's page names for search engines."""
    m = re.search(r"citation_pdf_url\"\s+content=\"([^\"]+)\"", page)
    return urllib.parse.quote(html.unescape(m[1]).replace("http:", "https:"), safe=":/%+?=&") if m else None


def fetch(kind: str, name: str, url: str, folder: Path) -> tuple[str, str, int]:
    """Returns (status, file, bytes)."""
    s = site(url)
    host = s.host
    pages: list[str] = []
    if kind == "resolve":
        with s.open(url) as r:
            page = r.read(3_000_000).decode(errors="replace")
            m = re.search(r"/viewer/image/([\w.-]+)/", r.url) or re.search(r"/api/v1/records/([\w.-]{4,})/", page)
        if not m:
            return "no record found", "", 0
        name, url, kind = m[1], f"https://{host}/viewer/api/v1/records/{m[1]}/plaintext/", "goobi"
    elif kind == "slub":
        with s.open(url) as r:
            page = r.read(3_000_000).decode(errors="replace")
        links = [u for u in re.findall(r'href="(https://digital\.slub-dresden\.de/data/[^"]+\.pdf)"', page)
                 if not re.search(r"/\d{8}\.tif\.pdf$", u)]
        if not links:
            return "no pdf offered", "", 0
        url, kind = links[0], "pdf"
    elif kind == "page":
        url, kind = find_pdf(read(url)[0]), "pdf"
        if not url:
            return "no pdf offered", "", 0
    elif kind == "freiburg":
        m = re.search(r"https?://dl\.ub\.uni-freiburg\.de/diglit/([\w-]+)", read(url)[0])
        if not m:
            return "no record found", "", 0
        host, name, kind = "dl.ub.uni-freiburg.de", m[1], "pdf"
        if "digi-downloadPdf.fcgi" not in read(f"https://{host}/diglit/{name}")[0]:
            return "no pdf offered", "", 0
        url = f"https://{host}/cgi-bin/digi-downloadPdf.fcgi?projectname={name}"
    elif kind == "mets":
        xml, at = read(url)
        if m := re.search(r"https://tudigit[\w./-]+/mets/([\w-]+)\.xml", xml):  # Darmstadt: a page that names the METS
            xml, host, name = read(m[0])[0], site(at).host, m[1]
        kind, pages = mets_pages(xml)
    elif kind == "iiif":
        kind, pages = "scans", iiif_pages(read(url)[0])
    elif kind == "kramerius":  # its text reads Fraktur as roman type
        kind, pages = "scans", [f"{url.partition('/items/')[0]}/items/{c['pid']}/image"
                                for c in json.loads(read(url)[0])["children"]["own"] if c["relation"] == "hasPage"]
    elif kind == "kitodo":
        kind = "text"
        pages, scans = kitodo_pages(read(url)[0])
        if pages:
            probe = folder / host / f"{name}.txt.gz"
            probe.parent.mkdir(exist_ok=True)
            if poor(by_page(kind, pages, probe, {len(pages) * k // 10 for k in range(2, 9)} - {0})):
                shutil.rmtree(probe.with_suffix(".pages"))
                kind, pages = "scans", scans
    if kind in ("text", "scans") and not pages:
        return "no pages offered", "", 0
    ext = "txt.gz" if kind in ("goobi", "text") else "pdf"
    (folder / host).mkdir(exist_ok=True)
    path = folder / host / f"{re.sub(r'[^\w.-]+', '_', name)[:150]}.{ext}"
    if path.exists():
        return "ok", str(path.relative_to(folder)), path.stat().st_size
    if pages:
        return "ok", str(path.relative_to(folder)), by_page(kind, pages, path)
    try:
        r = site(url).open(url)
    except urllib.error.HTTPError as e:
        # Goobi names this address itself when a book is too large for one text.
        if kind != "goobi" or e.code != 400 or b"plaintext.zip" not in e.read(2000):
            raise
        with site(url).open(url.rstrip("/") + ".zip") as r:
            size = unzip(r, path)
        return ("ok", str(path.relative_to(folder)), size) if size else ("no text", "", 0)
    with r:
        kind_ok = "text/plain" if kind == "goobi" else "pdf"
        if kind_ok not in r.headers.get("Content-Type", ""):
            return f"unexpected {r.headers.get('Content-Type')}", "", 0
        size = save(r, path, kind == "goobi")
    return ("ok", str(path.relative_to(folder)), size) if size else ("no text", "", 0)


def order(jobs: list[dict]) -> list[dict]:
    """Years near 1938 first, but one book of every town before a second one."""
    seen: dict[str, int] = defaultdict(int)
    ranked = []
    for job in sorted(jobs, key=lambda j: abs(j["year"] - 1938)):
        town = job["books"][0].split("/")[0]
        ranked.append((seen[town] + 100 * town.startswith(("Deutsch", "Bundesrep")), job))  # firms only: last
        seen[town] += 1
    return [job for _, job in sorted(ranked, key=lambda x: x[0])]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("--first", type=int, default=1925)
    ap.add_argument("--last", type=int, default=1965)
    ap.add_argument("--host", nargs="*", help="only these sites")
    ap.add_argument("--skip", nargs="*", default=[], help="not these sites")
    ap.add_argument("--limit", type=int, help="books per site")
    ap.add_argument("--budget", type=float, default=60, help="GB to download in this run")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    a.folder.mkdir(parents=True, exist_ok=True)
    # Books fetched page by page keep more than a thousand images open while the PDF is written.
    resource.setrlimit(resource.RLIMIT_NOFILE, (min(65536, resource.getrlimit(resource.RLIMIT_NOFILE)[1]),) * 2)
    index = a.folder / "index.jsonl"
    past = [json.loads(line) for line in index.read_text().splitlines()] if index.exists() else []
    done = {r["key"] for r in past if r["final"]}
    have = {b: r["key"].split("/")[0] for r in past if r["file"] for b in r["books"]}
    jobs: dict[str, dict] = {}
    rows = [b for name in sorted(Path("catalog").glob("address_books*.csv")) for b in csv.DictReader(name.open())]
    for b in rows:
        if not b["first_year"] or int(b["last_year"]) < a.first or int(b["first_year"]) > a.last:
            continue
        for link in b["links"].split():
            if p := plan(link):
                key = f"{urllib.parse.urlsplit(p[2]).hostname}/{p[1]}"
                job = jobs.setdefault(key, {"key": key, "plan": p, "books": [], "year": int(b["last_year"])})
                if b["title"] not in job["books"]:
                    job["books"].append(b["title"])
    todo = defaultdict(list)
    for key, job in jobs.items():
        host = {"freiburg": "dl.ub.uni-freiburg.de"}.get(job["plan"][0], key.split("/")[0])
        if key not in done and host not in a.skip and (not a.host or host in a.host):
            todo[host].append(job)
    todo = {h: order(v)[:a.limit] for h, v in todo.items()}
    print(f"{len(jobs)} books, {len(done & set(jobs))} finished", {h: len(v) for h, v in todo.items()}, flush=True)
    if a.dry_run:
        return
    lock = threading.Lock()
    total = 0

    def work(host, items):
        nonlocal total
        failures = 0
        for job in items:
            if all(have.get(b, host) != host for b in job["books"]):
                continue  # another library has already given us this book
            if total > a.budget * 1e9:
                print(f"{host}: stopped, the budget for this run is used up", flush=True)
                return
            final, stop = True, False
            try:
                status, file, size = fetch(*job["plan"], a.folder)
                failures = 0
            except BotCheck as e:
                status, file, size, final, stop = f"not allowed: {e}", "", 0, False, True
            except Refused as e:
                status, file, size = f"not allowed: {e}", "", 0
            except urllib.error.HTTPError as e:
                status, file, size = f"http {e.code}", "", 0
                final = e.code in (404, 410)
                failures += not final
            except (OSError, ValueError, LookupError) as e:
                status, file, size, final = f"{type(e).__name__}: {e}"[:150], "", 0, False
                failures += 1
            row = {"key": job["key"], "books": job["books"], "url": job["plan"][2], "status": status,
                   "file": file, "bytes": size, "final": final}
            if host in PRIVATE:
                row["private"] = True
            with lock, index.open("a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                total += (a.folder / file).stat().st_size if file else 0
                have.update(dict.fromkeys(job["books"] if file else [], host))
            if failures >= 4 or stop:
                print(f"{host}: stopped ({status})", flush=True)
                return
        print(f"{host}: finished", flush=True)

    threads = [threading.Thread(target=work, args=x) for x in todo.items()]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


if __name__ == "__main__":
    main()
