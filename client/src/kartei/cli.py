"""Command line entry point."""

from __future__ import annotations

import argparse
import asyncio
import json
import threading
from pathlib import Path

import pypdfium2

from . import imaging, reader
from .nara import HttpRangeFile, reel_url


def frame_range(text: str) -> list[int]:
    first, _, last = text.partition("-")
    frames = list(range(int(first), int(last or first) + 1))
    if not frames or frames[0] < 1:
        raise argparse.ArgumentTypeError("use e.g. 200-249")
    return frames


def read(args) -> None:
    done = set()
    if args.out.exists():  # resume: skip frames that already have a result
        for line in args.out.read_text().splitlines():
            row = json.loads(line)
            if row["reel"] == args.reel and row["model"] == args.model and "error" not in row:
                done.add(row["frame"])
    pdf = pypdfium2.PdfDocument(args.pdf or HttpRangeFile(reel_url(args.reel)))
    lock = threading.Lock()  # PDFium is not thread-safe

    def load(frame, box):
        with lock:
            return imaging.crop(imaging.render(pdf, frame, imaging.READ_DPI), box)

    todo, skipped = [], 0
    for n in args.frames:
        if n in done or n > len(pdf):
            continue
        f = imaging.analyse(imaging.render(pdf, n, imaging.DETECT_DPI))
        if f.kind == "front":
            todo.append((n, lambda n=n, box=f.crop: load(n, box)))
        else:
            skipped += 1
    print(f"{len(todo)} card frames to read, {skipped} without a card front, {len(done)} already done")
    if not todo:
        return
    if args.dry_run:
        size = sum(len(reader.encode(get())) for _, get in todo)
        print(f"dry run: nothing sent; images would be {size / 1e6:.1f} MB")
        return
    if args.backend == "doubleword":
        print("24-hour batch: keep this running; results are saved as they arrive")
    backend = reader.make_backend(args.backend, args.model, args.base_url)
    failed = 0
    with args.out.open("a") as out:

        def save(row):
            nonlocal failed
            failed += "error" in row
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()

        asyncio.run(reader.read_all(backend, args.reel, todo, save))
    print(f"done: {len(todo) - failed} read, {failed} failed -> {args.out}")


def main() -> None:
    p = argparse.ArgumentParser(prog="kartei")
    sub = p.add_subparsers(required=True)
    r = sub.add_parser("read", help="read cards from a range of frames")
    r.add_argument("reel", help="e.g. A3340-MFOK-Z0097")
    r.add_argument("frames", type=frame_range, help="e.g. 200-249")
    r.add_argument("--backend", choices=["local", "openai", "doubleword"], default="local")
    r.add_argument("--model", required=True)
    r.add_argument("--base-url")
    r.add_argument("--pdf", type=Path, help="use a downloaded reel instead of fetching from NARA")
    r.add_argument("--out", type=Path, default=Path("readings.jsonl"))
    r.add_argument("--dry-run", action="store_true", help="prepare images but send nothing")
    r.set_defaults(run=read)
    args = p.parse_args()
    args.run(args)
