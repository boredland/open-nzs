"""Read scanned address books on a graphics card with Kraken and the model `german_print` of UB Mannheim.

Usage: python tools/address_book_gpu.py data/address_books data/address-books-branch --model german_print.mlmodel

Reads books that have no text yet, then books that Tesseract read, those nearest 1938 first, at last books
marked "again": true in index.jsonl, whose text from the library is poor. The processor
only finds columns and lines (address_book_layout.py); the card reads the lines. Pages that the
card is unsure about keep Tesseract's text. A stopped run loses at most the book it was reading.
Pauses while the card is too hot. Needs `kraken`, `pypdfium2`, `opencv-python-headless` and Tesseract.
Model: https://zenodo.org/records/10519596 (CC0).
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

import cv2
import numpy as np
import pypdfium2

sys.path.insert(0, str(Path(__file__).resolve().parent))
import address_book_layout as layout  # noqa: E402
import address_book_text as books  # noqa: E402

UNSURE = 3.5  # mean score of the letters (no percentage); below it Tesseract was better on 104 random pages (December 2026)
WIDTHS = (800, 1200, 1600, 2000, 2400)  # the card prepares itself for every new size, so there are few
HEIGHT = 120  # of a line, fixed by the model
HOT, COOL = 92, 78  # Celsius, hottest spot of the card


def cut(job) -> list:
    """The lines of a page as (picture, width), None between columns. [] if the page is broken."""
    path, n = job
    cv2.setNumThreads(1)
    try:
        p, b, L = layout.page(books.image(pypdfium2.PdfDocument(path)[n]))
        edges, out = layout.columns(b, L), []
        for x, y in zip(edges, edges[1:]):
            for line in layout.lines(p[:, x:y], L):
                w = min(WIDTHS[-1] - 32, max(8, round(line.shape[1] * HEIGHT / line.shape[0])))
                line = cv2.resize(line, (w, HEIGHT), interpolation=cv2.INTER_AREA if line.shape[0] > HEIGHT else cv2.INTER_CUBIC)
                out.append(line.max() - line)
            out.append(None)
        return out
    except Exception as e:
        print(f"{path} page {n + 1}: {type(e).__name__}: {e}", flush=True)
        return []


def old_pages(path: Path) -> dict[int, str]:
    """Page number -> text of a book that was read before."""
    text = "".join(p.read_text(errors="replace") for p in parts(path))
    found = re.split(r"(?m)^=== page (\d+) ===\n?", text)
    return {int(n): t.strip() for n, t in zip(found[1::2], found[2::2])}


def parts(path: Path) -> list[Path]:
    more = [path.with_suffix(f".part{n}.txt") for n in range(2, 100)]
    return [p for p in [path, *more] if p.exists()]


class Card:
    def __init__(self, model: Path, sensor: Path | None, batch: int):
        import torch
        from kraken.tasks import RecognitionTaskModel
        torch.set_num_threads(2)
        self.torch, self.sensor, self.looked, self.batch = torch, sensor, 0., batch
        self.net = RecognitionTaskModel.load_model(str(model)).net.cuda().half().eval()  # half precision: same text, much faster

    def cool(self) -> None:
        if not self.sensor or time.time() - self.looked < 5:
            return
        self.looked = time.time()
        limit = HOT
        while (now := int(self.sensor.read_text()) / 1000) > limit:
            print(f"card at {now:.0f} C, waiting", flush=True)
            limit = COOL
            time.sleep(20)

    def read(self, batch: list) -> list[tuple[str, float]]:
        """Text and mean score of each line picture."""
        self.cool()
        torch = self.torch
        width = next(w for w in WIDTHS if w >= max(x.shape[1] for x in batch) + 32)
        a = np.zeros((self.batch, 1, HEIGHT, width), np.uint8)
        for i, x in enumerate(batch):
            a[i, 0, :, 16:16 + x.shape[1]] = x
        size = [x.shape[1] + 32 for x in batch] + [width] * (self.batch - len(batch))
        with torch.inference_mode():
            o, long = self.net(torch.from_numpy(a).cuda().half() / 255, torch.tensor(size))
            score, label = (o.squeeze(2) if o.dim() == 4 else o).float().max(1)
        score, label, out = score.cpu().numpy(), label.cpu().numpy(), []
        for i in range(len(batch)):
            v, s = label[i, :int(long[i])], score[i, :int(long[i])]
            letters = [(int(x), k, k, 1.) for k, x in enumerate(v) if x and (k == 0 or v[k - 1] != x)]
            out.append(("".join(c[0] for c in self.net.codec.decode(letters)), float(s[v > 0].mean()) if letters else 0.))
        return out


def read_book(path: Path, card, pool, workers: int) -> list[tuple[str, float]]:
    """Text and score of every page. Lines wait until a batch of similar width is full."""
    total = len(pypdfium2.PdfDocument(path))
    texts, waiting = {}, {w: [] for w in WIDTHS}

    def flush(w):
        batch, waiting[w] = waiting[w][:card.batch], waiting[w][card.batch:]
        for (n, i, _), r in zip(batch, card.read([x[2] for x in batch])):
            texts[n][i] = r

    ahead, todo = deque(), iter(range(total))
    for n in todo:
        ahead.append((n, pool.submit(cut, (str(path), n))))
        if len(ahead) < 3 * workers and n + 1 < total:
            continue
        while ahead and (len(ahead) >= 3 * workers or n + 1 == total):
            m, job = ahead.popleft()
            found = job.result()
            texts[m] = [None] * len(found)
            for i, x in enumerate(found):
                if x is not None:
                    w = next(w for w in WIDTHS if w >= x.shape[1] + 32)
                    waiting[w].append((m, i, x))
                    if len(waiting[w]) >= card.batch:
                        flush(w)
    for w in WIDTHS:
        while waiting[w]:
            flush(w)
    out = []
    for n in range(total):
        got = [r for r in texts[n] if r]
        out.append(("\n".join(r[0] if r else "" for r in texts[n]), sum(r[1] for r in got) / len(got) if got else 0.))
    return out


def unread(row: dict | None, book: dict) -> bool:
    """No text yet, or only Tesseract's. "again" in the list also asks for books with a poor text from the library."""
    return not row or row["text"].startswith("tesseract") or bool(book.get("again")) and row["text"].startswith("from the library")


def choose(books_file: dict, known: dict, last: int, private: bool) -> list[tuple[str, str, str, str]]:
    """(scan, text file, title, year) of the books to read, in order."""
    out = []
    for name, b in books_file.items():
        title = " | ".join(b["books"])
        year = re.search(r"\b1[89]\d\d\b", title)
        target = re.sub(r"\.pdf$", ".txt", name)
        if (not name.endswith(".pdf") or name.startswith(books.LEFT_OUT) or not year or int(year[0]) > last
                or b.get("private", False) != private):
            continue
        if unread(known.get(target), b):
            out.append((bool(b.get("again")), target in known, abs(int(year[0]) - 1938), name, target, title, year[0]))
    return [x[3:] for x in sorted(out)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--batch", type=int, default=64, help="lines at once; a fast card with much memory is faster with 256")
    ap.add_argument("--last", type=int, default=1955, help="skip later books: they may still be under copyright")
    ap.add_argument("--limit", type=int, default=10**9, help="stop after so many books")
    ap.add_argument("--sensor", type=Path, help="file with the card's temperature in thousandths of a degree")
    ap.add_argument("--private", action="store_true", help="only books that must not be published")
    a = ap.parse_args()
    if a.private and (a.out / ".git").exists():
        ap.error("the output folder is a git branch, but these books must not be published")
    os.nice(10)
    index = a.out / "index.csv"
    known = books.load_index(index)
    listed = {r["file"]: r for r in map(json.loads, (a.source / "index.jsonl").read_text().splitlines()) if r["file"]}
    card = None
    # Fresh processes: copies of one that already uses the card can hang
    with ProcessPoolExecutor(a.workers, mp_context=get_context("spawn")) as pool:
        for name, target, title, year in choose(listed, known, a.last, a.private):
            if not a.limit:
                break
            path, start = a.source / name, time.time()
            mine = books.locked(a.out, target, wait=False)
            if not mine:
                continue  # another card is reading it
            try:
                known = books.load_index(index)
                if not unread(known.get(target), listed[name]):
                    continue
                if target not in known and books.has_text(pypdfium2.PdfDocument(path)):
                    continue  # address_book_text.py takes the text that is there
                card = card or Card(a.model, a.sensor, a.batch)
                read = read_book(path, card, pool, a.workers)
                unsure = [n for n, (_, score) in enumerate(read) if score < UNSURE]
                before = old_pages(a.out / target) if target in known else {}
                source = "from the library" if before and known[target]["text"].startswith("from the library") else "tesseract"
                if not before:
                    again = pool.map(books.read_page, [(path, n, False) for n in unsure])
                    before = {n + 1: books.tidy(t) for n, (_, t) in zip(unsure, again)}
                pages = [books.tidy(t) for t, _ in read]
                kept = [n for n in unsure if len(before.get(n + 1, "")) > 0]
                for n in kept:
                    pages[n] = before[n + 1]
            except Exception as e:
                print(f"{name}: {type(e).__name__}: {e}", flush=True)
                if card and "cuda" in str(e).lower() + type(e).__name__.lower():
                    raise  # the card is gone; reading on would only fail
                continue
            text = "\n\n".join(f"=== page {n} ===\n{t}" for n, t in enumerate(pages, 1))
            for p in parts(a.out / target)[1:]:
                p.unlink()
            (a.out / target).parent.mkdir(parents=True, exist_ok=True)
            books.write(a.out / target, text + "\n")
            books.save_index(index, {"file": target, "title": title, "year": year, "characters": len(text),
                                     "text": f"kraken by page: {len(pages) - len(kept)} german_print, {len(kept)} {source}",
                                     "note": "", "source": listed[name]["url"]})
            took = time.time() - start
            print(f"{time.strftime('%F %H:%M')} {target}: {len(pages)} pages, {len(kept)} kept, {len(text):,} characters, "
                  f"{len(pages) / took * 3600:.0f} pages/h", flush=True)
            a.limit -= 1
    print("nothing left to read" if a.limit else "enough books for now", flush=True)


if __name__ == "__main__":
    main()
