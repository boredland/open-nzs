"""Turn downloaded address books into plain text, one file per book.

Usage: python tools/address_book_text.py data/address_books <output folder> [--workers 12]

Text that a site or PDF already contains is taken as it is. Other PDFs are read with
Tesseract: every page with `german_print` (UB Mannheim, trained on real prints) first, and if that is
unsure also as roman type (`deu`) and as Fraktur (`frk`), keeping the surest result.
Put all three models into data/tessdata, `german_print` from
https://ub-backup.bib.uni-mannheim.de/~stweil/tesstrain/german_print/tessdata_fast/ (lowest error in the
name). Without that folder only `frk` and `deu` are used. Library texts that read Fraktur wrongly get a note.
Books that are done are skipped, so it can run again after more downloads.
Books whose library marks them "in copyright" are left out; read them with `--private`
into a folder of their own (data/address_book_text_private).
Needs `pypdfium2`, `opencv-python-headless` and Tesseract with German data.
"""

import argparse
import csv
import fcntl
import gzip
import json
import os
import re
import statistics
import subprocess
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import pypdfium2

os.environ["OMP_THREAD_LIMIT"] = "1"  # one core per page is faster overall
TESSDATA = Path(__file__).resolve().parent.parent / "data" / "tessdata"
MODELS = ("frk", "deu")
if (TESSDATA / "german_print.traineddata").exists():
    os.environ["TESSDATA_PREFIX"] = str(TESSDATA)
    MODELS = ("german_print", "deu", "frk")
IMAGE = 3  # pdfium's number for image objects
SURE = 80  # mean word confidence; Fraktur read as roman type stays below 70, the right model is usually above
PART = 80_000_000  # characters per file; GitHub refuses files over 100 MB
FIELDS = ["file", "title", "year", "characters", "text", "note", "source"]
# "ftr." for "str.": the long s of Fraktur taken for f, j or i.
RIGHT = re.compile(r"str\.|straße|meister|schaft")
WRONG = re.compile(r"[fji]tr\.|[fj]traße|mei[jf]ter|[fj]chaft")
ODD = re.compile(r"[©®£$<>{}\\|^_*•»«\x00-\x08\x0e-\x1f\u0400-\u04ff]")
PICKED = ("von-hand/", "img.sub.uni-hamburg.de/")  # folders of books that a person found
MISREAD = "Fraktur misread by the library"
# Left out on purpose: the Jewish address books of Berlin, 1929-31. They do not help to check party cards.
LEFT_OUT = "digital.zlb.de/34039536_"


def image(page):
    """The scan at its own resolution; small scans are doubled, which Tesseract reads better."""
    widths = [o.get_px_size()[0] * page.get_width() / max(1, o.get_width()) if hasattr(o, "get_width")
              else o.get_px_size()[0] for o in page.get_objects(filter=[IMAGE])]
    width = min(max(widths, default=2000), 5000)
    scale = width / page.get_width() * (2 if width < 1500 else 1)
    return page.render(scale=scale, grayscale=True).to_numpy().squeeze()


def tesseract(img, lang: str) -> tuple[float, str]:
    """Mean confidence of the longer words, and the text."""
    png = cv2.imencode(".png", img)[1].tobytes()
    r = subprocess.run(["tesseract", "-", "-", "-l", lang, "--psm", "3", "tsv"], input=png, capture_output=True,
                       timeout=600, check=True)
    lines, conf, last = [], [], None
    for row in r.stdout.decode(errors="replace").splitlines()[1:]:
        c = row.split("\t")
        if len(c) != 12 or c[0] != "5" or not c[11].strip():
            continue
        if last is None or c[2:4] != last[:2]:
            lines += [[], []]  # a blank line between paragraphs
        elif c[4] != last[2]:
            lines.append([])
        last = c[2:5]
        lines[-1].append(c[11])
        if len(c[11].strip()) > 3:
            conf.append(float(c[10]))
    return statistics.mean(conf) if conf else 0, "\n".join(" ".join(words) for words in lines)


def read_page(job) -> tuple[str, str]:
    """(model used, text)"""
    path, n, embedded = job
    try:
        page = pypdfium2.PdfDocument(path)[n]
        if embedded:
            return "embedded", page.get_textpage().get_text_range()
        img = image(page)
        best = (-1, "", "")
        for model in MODELS:
            sure, text = tesseract(img, model)
            best = max(best, (sure, model, text), key=lambda x: x[0])
            if best[0] >= SURE:
                break
        return best[1:]
    except Exception as e:  # one broken page must not lose the book
        return "failed", f"[page not read: {type(e).__name__}]"


def misread(text: str) -> bool:
    good, bad = len(RIGHT.findall(text)), len(WRONG.findall(text))
    return bad > 50 and bad > good / 2


def garbled(text: str) -> bool:
    """Fraktur read as roman type often comes out with symbols or Cyrillic letters inside words."""
    words = re.findall(r"\S{4,}", text)
    return sum(bool(ODD.search(w)) for w in words) > len(words) / 10


def tidy(text: str) -> str:
    text = text.replace("ſ", "s").replace("⸗", "-").replace("\u00ad", "").replace("\ufffe", "").replace("\r", "")
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


def write(path: Path, text: str) -> None:
    """book.txt, and for very large books book.part2.txt and so on, cut at line ends."""
    n = 1
    while text:
        end = len(text) if len(text) <= PART else text.rfind("\n", 0, PART) + 1 or PART
        (path if n == 1 else path.with_suffix(f".part{n}.txt")).write_text(text[:end])
        text, n = text[end:], n + 1


def has_text(pdf) -> bool:
    """Does the PDF carry text that is good enough to take as it is?"""
    total = len(pdf)
    probe = [pdf[n].get_textpage().get_text_range() for n in sorted({total * k // 28 for k in range(4, 25)})]
    # A Fraktur page that the library read as roman type is better read again.
    sample = "\n".join(probe)
    return statistics.median(map(len, probe)) > 800 and not misread(sample) and not garbled(sample)


def pdf_text(path: Path, pool, ready: bool = False) -> tuple[str, str] | None:
    pdf = pypdfium2.PdfDocument(path)
    total = len(pdf)
    embedded = has_text(pdf)
    if ready and not embedded:
        return None
    pages = list(pool.map(read_page, [(path, n, embedded) for n in range(total)]))
    used = Counter(model for model, _ in pages)
    if used["failed"] > total / 10:
        raise RuntimeError(f"{used['failed']} of {total} pages failed")
    if embedded:
        method = "from the library"
    elif len(MODELS) == 2:
        method = f"tesseract by page: {used['frk']} Fraktur, {used['deu']} roman"
    else:  # german_print reads both kinds of type
        method = "tesseract by page: " + ", ".join(f"{used[m]} {m}" for m in MODELS)
    return "\n\n".join(f"=== page {n} ===\n{tidy(t)}" for n, (_, t) in enumerate(pages, 1)), method


def load_index(index: Path) -> dict[str, dict]:
    return {r["file"]: r for r in csv.DictReader(index.open())} if index.exists() else {}


def locked(out: Path, name: str = "index", wait: bool = True):
    """An open file that keeps others away until it is closed, or None if somebody has it.

    It lies beside the output folder, which holds nothing but what is published."""
    f = (out.parent / f"{out.name}.{name.replace('/', '_')}.lock").open("w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
    except BlockingIOError:
        f.close()
        return None
    return f


def save_index(index: Path, entry: dict) -> dict[str, dict]:
    """Add one book to what is in the file now: several programs may read books at the same time."""
    with locked(index.parent):
        known = load_index(index) | {entry["file"]: entry}
        tmp = index.with_suffix(".tmp")
        with tmp.open("w", newline="") as f:
            w = csv.DictWriter(f, FIELDS, lineterminator="\n")
            w.writeheader()
            w.writerows(known[k] for k in sorted(known))
        tmp.replace(index)
    return known


def first_of_town(books: dict, known: dict) -> dict[str, int]:
    """One book near 1938 for every town that has none yet, with its size."""
    def town(title):
        return re.split(r"[/(|]", title)[0].strip()

    done = {town(r["title"]) for r in known.values() if int(r["year"]) >= 1930}
    best = {}
    for name, b in books.items():
        title = " | ".join(b["books"])
        year = re.search(r"\b19[34]\d\b", title)
        if year and town(title) not in done and not b.get("private"):
            best.setdefault(town(title), []).append((abs(int(year[0]) - 1938), b["bytes"], name))
    return {name: size for _, size, name in map(min, best.values())}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--last", type=int, default=1955, help="skip later books: they may still be under copyright")
    ap.add_argument("--limit", type=int, default=10**9, help="stop after so many books, for example to publish them")
    ap.add_argument("--private", action="store_true",
                    help="only books that must not be published; give them another output folder")
    ap.add_argument("--ready", action="store_true",
                    help="only text that is already there; leave scans to address_book_gpu.py")
    a = ap.parse_args()
    if a.private and (a.out / ".git").exists():
        ap.error("the output folder is a git branch, but these books must not be published")
    os.nice(19)
    a.out.mkdir(parents=True, exist_ok=True)
    index = a.out / "index.csv"
    known = load_index(index)
    books = {r["file"]: r for r in map(json.loads, (a.source / "index.jsonl").read_text().splitlines()) if r["file"]}
    with ProcessPoolExecutor(a.workers) as pool:
        # Books that a person picked first, then a first book for towns without one (the largest
        # book is mostly the largest town), then ready-made text, then small PDFs.
        first = first_of_town(books, known)
        for name, b in sorted(books.items(), key=lambda x: (
                not x[0].startswith(PICKED), -first.get(x[0], 0), x[0].endswith(".pdf"), x[1]["bytes"])):
            title = " | ".join(b["books"])
            year = re.search(r"\b1[89]\d\d\b", title)
            target = re.sub(r"\.(txt\.gz|pdf)$", ".txt", name)
            if target in known or name.startswith(LEFT_OUT) or not year or int(year[0]) > a.last or b.get("private", False) != a.private:
                continue
            if not a.limit:
                break
            path = a.source / name
            try:
                if name.endswith(".gz"):
                    text, method = tidy(gzip.open(path, "rt", errors="replace").read()), "from the library"
                else:
                    found = pdf_text(path, pool, a.ready)
                    if not found:
                        continue
                    text, method = found
            except Exception as e:
                print(f"{name}: {type(e).__name__}: {e}", flush=True)
                continue
            (a.out / target).parent.mkdir(exist_ok=True)
            write(a.out / target, text + "\n")
            known = save_index(index, {"file": target, "title": title, "year": year[0], "characters": len(text),
                             "text": method, "note": MISREAD if method == "from the library" and misread(text) else "",
                             "source": b["url"]})
            print(f"{target}: {len(text):,} characters, {method}", flush=True)
            a.limit -= 1


if __name__ == "__main__":
    main()
