"""Command line entry point."""

from __future__ import annotations

import argparse
import asyncio
import json
import threading
import webbrowser
from pathlib import Path

import pypdfium2

from . import gold, imaging, reader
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


def read_gold(args) -> None:
    """Read all sampled test cards with one model, as suggestions and for scoring."""
    import cv2

    out_path = args.folder / "readings.jsonl"
    done = set()
    for line in out_path.read_text().splitlines() if out_path.exists() else []:
        r = json.loads(line)
        if r["model"] == args.model and "error" not in r:
            done.add((r["reel"], r["frame"]))
    rows = [r for r in json.loads((args.folder / "sample.json").read_text())
            if (r["reel"], r["frame"]) not in done]
    print(f"{len(rows)} cards to read, {len(done)} already done")
    if not rows:
        return
    backend = reader.make_backend(args.backend, args.model, args.base_url)
    failed = 0
    with out_path.open("a") as out:

        def save(row):
            nonlocal failed
            failed += "error" in row
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()

        def load(r):
            return cv2.imread(str(args.folder / "images" / f"{r['id']}.png"), cv2.IMREAD_GRAYSCALE)

        frames = [((r["reel"], r["frame"]), lambda r=r: load(r)) for r in rows]
        asyncio.run(reader.read_all(backend, None, frames, save))
    print(f"done: {len(rows) - failed} read, {failed} failed")


def label(args) -> None:
    server = gold.make_server(args.folder, args.port)
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"open {url}  (Ctrl+C to stop; every card is saved as you go)", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


def score(args) -> None:
    for model, cells in gold.score(args.folder).items():
        print(model)
        for f in gold.FIELDS:
            if f in cells:
                right, n = cells[f]
                print(f"  {f:16}{100 * right / n:6.1f}%  ({right}/{n})")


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

    s = sub.add_parser("sample", help="draw random test cards for hand checking")
    s.add_argument("--reels", type=Path, required=True, help="catalog/reels.csv")
    s.add_argument("--count", type=int, default=300)
    s.add_argument("--purpose", choices=["test", "train"], default="test")
    s.add_argument("--avoid", type=Path, help="test folder whose reels must not be used")
    s.set_defaults(run=lambda a: gold.sample(a.folder, a.reels, a.count, kind=a.purpose, avoid=a.avoid))
    t = sub.add_parser("export-training", help="turn checked training cards into training data")
    t.add_argument("folder", type=Path)
    t.add_argument("--test", type=Path, default=Path("gold"), help="test folder, to rule out overlap")
    t.add_argument("--out", type=Path, required=True)
    t.set_defaults(run=lambda a: print(gold.export_training(a.folder, a.test, a.out)))
    g = sub.add_parser("read-gold", help="read the test cards with a model")
    g.add_argument("--backend", choices=["local", "openai", "doubleword"], default="local")
    g.add_argument("--model", required=True)
    g.add_argument("--base-url")
    g.set_defaults(run=read_gold)
    b = sub.add_parser("label", help="open the local page for checking cards")
    b.add_argument("--port", type=int, default=8765)
    b.add_argument("--no-browser", action="store_true")
    b.set_defaults(run=label)
    c = sub.add_parser("score", help="compare model readings with the checked cards")
    c.set_defaults(run=score)
    for x in (s, g, b, c):
        x.add_argument("--folder", type=Path, default=Path("gold"))
    args = p.parse_args()
    args.run(args)
