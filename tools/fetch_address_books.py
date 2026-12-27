"""Download address books listed in catalog/address_books.csv, politely.

Usage: python tools/fetch_address_books.py data/address_books [--first 1925] [--last 1965]

Takes, per book, the first of these that a site offers:
  text  the whole OCR text in one request (Goobi viewer sites)
  pdf   the whole book as PDF (SLUB Dresden, direct links)

One request at a time per site, with the pause its robots.txt asks for (at least 3 s).
Paths that robots.txt forbids are skipped, and a site that refuses us is left alone.
Run it again to continue; results are listed in index.jsonl.
"""

import argparse
import csv
import gzip
import json
import re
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
# DigiBib (CompGen) has no text and guards its page images with a bot check: leave it alone.
NO_BOTS = {"www.digibib.genealogy.net"}


class Refused(Exception):
    pass


class Site:
    """Robots rules and pacing for one host."""

    def __init__(self, host: str):
        self.host, self.rules, self.delay, self.last = host, [], 3.0, 0.0
        try:
            with self._open(f"https://{host}/robots.txt") as r:
                if "html" not in r.headers.get("Content-Type", ""):
                    self._parse(r.read(200_000).decode(errors="replace"))
        except urllib.error.HTTPError as e:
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
    if p.path.lower().endswith(".pdf"):
        return "pdf", Path(urllib.parse.unquote(p.path, errors="replace")).stem, link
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


def fetch(kind: str, name: str, url: str, folder: Path) -> tuple[str, str, int]:
    """Returns (status, file, bytes)."""
    s = site(url)
    host = s.host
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
    ext = "txt.gz" if kind == "goobi" else "pdf"
    (folder / host).mkdir(exist_ok=True)
    path = folder / host / f"{re.sub(r'[^\w.-]+', '_', name)[:150]}.{ext}"
    if path.exists():
        return "ok", str(path.relative_to(folder)), path.stat().st_size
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("--first", type=int, default=1925)
    ap.add_argument("--last", type=int, default=1965)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    a.folder.mkdir(parents=True, exist_ok=True)
    index = a.folder / "index.jsonl"
    done = {r["key"] for r in map(json.loads, index.read_text().splitlines()) if r["final"]} if index.exists() else set()
    jobs: dict[str, dict] = {}
    with open("catalog/address_books.csv") as f:
        for b in csv.DictReader(f):
            if not b["first_year"] or int(b["last_year"]) < a.first or int(b["first_year"]) > a.last:
                continue
            for link in b["links"].split():
                if p := plan(link):
                    key = f"{urllib.parse.urlsplit(p[2]).hostname}/{p[1]}"
                    job = jobs.setdefault(key, {"key": key, "plan": p, "books": []})
                    if b["title"] not in job["books"]:
                        job["books"].append(b["title"])
    todo = defaultdict(list)
    for key, job in jobs.items():
        if key not in done:
            todo[urllib.parse.urlsplit(job["plan"][2]).hostname].append(job)
    print(f"{len(jobs)} books, {len(done & set(jobs))} finished", {h: len(v) for h, v in todo.items()}, flush=True)
    if a.dry_run:
        return
    lock = threading.Lock()

    def work(host, items):
        failures = 0
        for job in items:
            final = True
            try:
                status, file, size = fetch(*job["plan"], a.folder)
                failures = 0
            except Refused as e:
                status, file, size = f"not allowed: {e}", "", 0
            except urllib.error.HTTPError as e:
                status, file, size = f"http {e.code}", "", 0
                final = e.code in (404, 410)
                failures += not final
            except (OSError, ValueError) as e:
                status, file, size, final = f"{type(e).__name__}: {e}"[:150], "", 0, False
                failures += 1
            with lock, index.open("a") as f:
                f.write(json.dumps({"key": job["key"], "books": job["books"], "url": job["plan"][2], "status": status,
                                    "file": file, "bytes": size, "final": final}, ensure_ascii=False) + "\n")
            if failures >= 4:
                print(f"{host}: stopped after repeated errors ({status})", flush=True)
                return
        print(f"{host}: finished", flush=True)

    threads = [threading.Thread(target=work, args=x) for x in todo.items()]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


if __name__ == "__main__":
    main()
