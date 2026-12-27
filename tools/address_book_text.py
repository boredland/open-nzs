"""Turn downloaded address books into plain text, one file per book.

Usage: python tools/address_book_text.py data/address_books <output folder> [--workers 12]

Text that a site or PDF already contains is taken as it is. Other PDFs are read with
Tesseract: every page as Fraktur (`frk`) first, and if that is unsure also as roman type
(`deu`), keeping the surer result. Library texts that read Fraktur wrongly get a note.
Books that are done are skipped, so it can run again while downloads continue.
Needs `pypdfium2`, `opencv-python-headless` and Tesseract with German data.
"""

import argparse
import csv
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
IMAGE = 3  # pdfium's number for image objects
SURE = 80  # mean word confidence; Fraktur read as roman type stays below 70, the right model is usually above
PART = 80_000_000  # characters per file; GitHub refuses files over 100 MB
FIELDS = ["file", "title", "year", "characters", "text", "note", "source"]
# "ftr." for "str.": the long s of Fraktur taken for f, j or i.
RIGHT = re.compile(r"str\.|straße|meister|schaft")
WRONG = re.compile(r"[fji]tr\.|[fj]traße|mei[jf]ter|[fj]chaft")
MISREAD = "Fraktur misread by the library"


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
        sure, text = tesseract(img, "frk")
        if sure < SURE:
            roman, other = tesseract(img, "deu")
            if roman > sure:
                return "deu", other
        return "frk", text
    except Exception as e:  # one broken page must not lose the book
        return "failed", f"[page not read: {type(e).__name__}]"


def misread(text: str) -> bool:
    good, bad = len(RIGHT.findall(text)), len(WRONG.findall(text))
    return bad > 50 and bad > good / 2


def tidy(text: str) -> str:
    text = text.replace("ſ", "s").replace("\u00ad", "").replace("\r", "")
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


def write(path: Path, text: str) -> None:
    """book.txt, and for very large books book.part2.txt and so on, cut at line ends."""
    n = 1
    while text:
        end = len(text) if len(text) <= PART else text.rfind("\n", 0, PART) + 1 or PART
        (path if n == 1 else path.with_suffix(f".part{n}.txt")).write_text(text[:end])
        text, n = text[end:], n + 1


def pdf_text(path: Path, pool) -> tuple[str, str]:
    pdf = pypdfium2.PdfDocument(path)
    total = len(pdf)
    probe = sorted({total * k // 7 for k in range(2, 6)})
    embedded = statistics.median(len(pdf[n].get_textpage().get_text_range()) for n in probe) > 800
    pages = list(pool.map(read_page, [(path, n, embedded) for n in range(total)]))
    used = Counter(model for model, _ in pages)
    if used["failed"] > total / 10:
        raise RuntimeError(f"{used['failed']} of {total} pages failed")
    method = "from the library" if embedded else f"tesseract by page: {used['frk']} Fraktur, {used['deu']} roman"
    return "\n\n".join(f"=== page {n} ===\n{tidy(t)}" for n, (_, t) in enumerate(pages, 1)), method


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--last", type=int, default=1955, help="skip later books: they may still be under copyright")
    a = ap.parse_args()
    os.nice(19)
    a.out.mkdir(parents=True, exist_ok=True)
    index = a.out / "index.csv"
    known = {r["file"]: r for r in csv.DictReader(index.open())} if index.exists() else {}
    books = {r["file"]: r for r in map(json.loads, (a.source / "index.jsonl").read_text().splitlines()) if r["file"]}
    with ProcessPoolExecutor(a.workers) as pool:
        # Ready-made text first, then small PDFs.
        for name, b in sorted(books.items(), key=lambda x: (x[0].endswith(".pdf"), x[1]["bytes"])):
            title = " | ".join(b["books"])
            year = re.search(r"\b1[89]\d\d\b", title)
            target = re.sub(r"\.(txt\.gz|pdf)$", ".txt", name)
            if target in known or not year or int(year[0]) > a.last:
                continue
            path = a.source / name
            try:
                if name.endswith(".gz"):
                    text, method = tidy(gzip.open(path, "rt", errors="replace").read()), "from the library"
                else:
                    text, method = pdf_text(path, pool)
            except Exception as e:
                print(f"{name}: {type(e).__name__}: {e}", flush=True)
                continue
            (a.out / target).parent.mkdir(exist_ok=True)
            write(a.out / target, text + "\n")
            known[target] = {"file": target, "title": title, "year": year[0], "characters": len(text),
                             "text": method, "note": MISREAD if method == "from the library" and misread(text) else "",
                             "source": b["url"]}
            tmp = index.with_suffix(".tmp")
            with tmp.open("w", newline="") as f:
                w = csv.DictWriter(f, FIELDS, lineterminator="\n")
                w.writeheader()
                w.writerows(known[k] for k in sorted(known))
            tmp.replace(index)
            print(f"{target}: {len(text):,} characters, {method}", flush=True)


if __name__ == "__main__":
    main()
