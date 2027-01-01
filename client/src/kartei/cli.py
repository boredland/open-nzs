"""Command line entry point."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import threading
import webbrowser
from pathlib import Path

import pypdfium2

from . import claude, gold, imaging, judge, opencode, reader, work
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


def open_places(args):
    if (args.groups or args.listed or args.wiki) and not args.places:
        raise SystemExit("--groups, --listed and --wiki need --places")
    if not args.places:
        return None
    from .places import Places  # needs the `books` extra

    return Places(args.places, args.groups, args.listed, args.wiki)


def open_books(args):
    if not args.books:
        if args.places or args.groups or args.listed or args.wiki or args.files:
            raise SystemExit("--places, --groups, --listed, --wiki and --files need --books")
        return None
    from .books import Books
    from .files import Files

    return Books(args.books, open_places(args), args.files and Files(args.files))


def build_files(args) -> None:
    from .files import build

    print(", ".join(f"{n} {name}" for name, n in build(args.entries, args.out).items()))


def build_places(args) -> None:
    from .places import build

    print(", ".join(f"{n} {name}" for name, n in build(args.ortsbuch, args.register, args.out).items()))


def build_groups(args) -> None:
    from .places import build_groups

    print(", ".join(f"{n} {name}" for name, n in build_groups(args.columns, args.out, args.without).items()))


def build_wiki(args) -> None:
    from .places import build_wiki

    print(", ".join(f"{n} {name}" for name, n in build_wiki(args.dumps, args.out).items()))


def build_books(args) -> None:
    from .books import build

    print("{books} books, {entries} entries".format(**build(args.texts, args.out, args.first, args.last, private=args.private)))


def label(args) -> None:
    serve(gold.make_server(args.folder, args.port, open_books(args)), args)


def build_review(args) -> None:
    from . import review

    print("{images} images with {questions} open questions, {finished} finished images".format(
        **review.build(args.folder, args.readings, args.images, args.test, open_books(args),
                       admin_api(args) if args.server else None)))


def run_review(args) -> None:
    from . import review

    serve(review.make_server(args.folder, args.port), args)


def serve(server, args) -> None:
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"open {url}  (Ctrl+C to stop; every answer is saved as you go)", flush=True)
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


def run_work(args) -> None:
    api = work.saved_api()
    left = args.max_cards
    if args.kind == "read" and args.backend == "claude":
        if not left:
            raise SystemExit("--backend claude needs --max-cards, so it cannot use up your plan unnoticed")
        print(f"using Claude Code, signed in with: {claude.check_login(args.allow_api_key)}")
    if args.kind == "read" and args.backend == "opencode":
        if not left:
            raise SystemExit("--backend opencode needs --max-cards, so it cannot use up your plan unnoticed")
        opencode.check_login(args.model or "")
        today = max(0, args.per_day - opencode.used_today())
        print(f"using your OpenCode Go plan, {today} cards left of today's {args.per_day}")
        left = min(left, today)
    allowed = left
    while True:
        if args.kind == "prep":
            more = work.run_prep(api, args.workers)
        else:
            if not args.model:
                raise SystemExit("reading needs --model")
            groups = args.groups
            if left is not None:
                groups = min(groups, work.groups_within(left))
                if not groups:
                    print(f"card limit reached ({allowed - left} read)")
                    return
            more = work.run_read(api, args.backend, args.model, args.base_url, groups, args.per_day)
            if left is not None:
                left -= more
        if args.once or not more:
            return


def admin_api(args) -> work.Api:
    token = os.environ.get("KARTEI_ADMIN_TOKEN")
    if not token:
        raise SystemExit("set KARTEI_ADMIN_TOKEN")
    return work.Api(args.server, token)


def submit_review(args) -> None:
    from . import review

    r = review.submit(admin_api(args), args.folder, args.by, open_books(args))
    print("{answered} images answered in full, {settled} settled now, {corrected} finished ones confirmed or corrected".format(**r))
    if r["alone"]:
        print(f"{r['alone']} more finished without a person: {r['arbitrated']} by the arbiter, the others by the order on film")
    if r["partly"]:
        print(f"{r['partly']} not sent: some of their questions are still open")
    if r["do_not_fit"]:
        print(f"{r['do_not_fit']} left open: the coordinator has other readings than this folder")


def run_backup(args) -> None:
    from . import backup

    api = admin_api(args)
    print("{rows} rows, {files} files ({new} new)".format(**backup.save(api, args.folder)), flush=True)
    if args.publish:  # the lists are loaded only now: a problem with them must not cost the backup
        args.places = open_places(args)
        if args.files:
            from .files import Files

            args.files = Files(args.files)
        print("published: {cards} cards from {images} images".format(**backup.publish(api, args.folder, args.publish, args.places, args.files)))


def run_restore(args) -> None:
    from . import backup

    print("{rows} rows and {files} files restored".format(**backup.restore(admin_api(args), args.folder, args.state)))


def run_judge(args) -> None:
    api = admin_api(args)
    if args.add_reels:
        for i in range(0, len(args.add_reels), 500):
            print(api("/admin/reels", {"reels": args.add_reels[i : i + 500]}))
    if args.push_gold:
        judge.push_gold(api, args.folder)
    if not args.setup_only:
        books, page = open_books(args), None
        if args.review:
            from . import online

            page = lambda: online.sync(api, args.review, args.folder, set(args.trusted), books)
        judge.loop(api, args.folder, args.once, books, page)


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
    t.add_argument("folder", type=Path, nargs="+", help="folders of `label` (training) or `review`")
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
    q = sub.add_parser("review-build", help="collect the fields on which readers disagree")
    q.add_argument("--readings", type=Path, nargs="+", required=True, help="readings.jsonl files; later ones win")
    q.add_argument("--images", type=Path, required=True)
    q.add_argument("--test", type=Path, default=Path("gold"), help="test folder, whose reels are refused")
    q.add_argument("--server", help="ask what this coordinator still has open (project owner only)")
    q.set_defaults(run=build_review)
    v = sub.add_parser("review", help="open the local page for settling those fields")
    v.add_argument("--port", type=int, default=8766)
    v.add_argument("--no-browser", action="store_true")
    v.set_defaults(run=run_review)
    y = sub.add_parser("review-submit", help="hand those answers to the coordinator (project owner only)")
    y.add_argument("--server", required=True)
    y.add_argument("--by", required=True, help="name to record with the answers")
    y.set_defaults(run=submit_review)
    k = sub.add_parser("books", help="turn address book texts into a file for --books")
    k.add_argument("--texts", type=Path, required=True, help="checkout of the address-books branch")
    k.add_argument("--private", type=Path, help="folder of texts that may not be published; their lines stay on this computer")
    k.add_argument("--out", type=Path, required=True)
    k.add_argument("--first", type=int, default=1920, help="earliest year")
    k.add_argument("--last", type=int, default=1955, help="latest year")
    k.set_defaults(run=build_books)
    k = sub.add_parser("places", help="turn the texts of two lists of places into a file for --places")
    k.add_argument("--ortsbuch", type=Path, required=True, help="folder with one text a page of Müllers Ortsbuch")
    k.add_argument("--register", type=Path, required=True, help="the same for the Amtliches Gemeindeverzeichnis")
    k.add_argument("--out", type=Path, required=True)
    k.set_defaults(run=build_places)
    k = sub.add_parser("groups", help="count the Ortsgruppen of each Gau in the Kern & Vanberg dataset, into a file for --groups")
    k.add_argument("--columns", type=Path, required=True, help="folder with the folders ok and zk made by tools/rdata_columns.c")
    k.add_argument("--without", metavar="REEL", help="leave this reel out, to measure on it")
    k.add_argument("--out", type=Path, required=True)
    k.set_defaults(run=build_groups)
    k = sub.add_parser("wiki-places", help="take the places out of three tables of German Wikipedia, into a file for --wiki")
    k.add_argument("--dumps", type=Path, required=True, help="folder with dewiki-latest-{geo_tags,page,redirect}.sql.gz from dumps.wikimedia.org")
    k.add_argument("--out", type=Path, required=True)
    k.set_defaults(run=build_wiki)
    k = sub.add_parser("files", help="turn fetched finding aid entries into a file for --files")
    k.add_argument("--entries", type=Path, required=True, help="folder made by tools/fetch_denazification.py")
    k.add_argument("--out", type=Path, required=True)
    k.set_defaults(run=build_files)
    c = sub.add_parser("score", help="compare model readings with the checked cards")
    c.set_defaults(run=score)
    n = sub.add_parser("login", help="sign in to a coordinator")
    n.add_argument("--server", required=True)
    n.add_argument("--agree-cc0", action="store_true", required=True, help="publish your contributions as CC0")
    n.add_argument("--dev", metavar="NAME", help="local test servers only")
    n.set_defaults(run=lambda a: work.login(a.server, a.dev))
    w = sub.add_parser("run", help="take work and do it, until there is none left")
    w.add_argument("kind", choices=["prep", "read"])
    w.add_argument("--once", action="store_true")
    w.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 2), help="processes for prep")
    w.add_argument("--backend", choices=["local", "openai", "doubleword", "claude", "opencode"], default="local")
    w.add_argument("--max-cards", type=int, metavar="N", help="read at most N card images, then stop")
    w.add_argument("--per-day", type=int, metavar="N", default=opencode.PER_DAY,
                   help="opencode: cards a day at most, over all runs (default %(default)s)")
    w.add_argument("--allow-api-key", action="store_true", help="claude: also run when it bills an API key")
    w.add_argument("--model")
    w.add_argument("--base-url")
    w.add_argument("--groups", type=int, default=12, help="card groups to take at once (up to 12)")
    w.set_defaults(run=run_work)
    m = sub.add_parser("next", help="take a few cards to read yourself (for agents)")
    m.add_argument("--model", required=True, help="the model doing the reading")
    m.add_argument("--groups", type=int, default=2)
    m.add_argument("--work", type=Path, default=Path("work"))
    m.set_defaults(run=lambda a: work.next_folder(work.saved_api(), a.model, a.groups, a.work))
    for name, text in (("submit", "hand in a folder from `next`"), ("extend", "keep a folder reserved for longer")):
        f = sub.add_parser(name, help=text)
        f.add_argument("folder_", metavar="folder", type=Path)
        if name == "submit":
            f.set_defaults(run=lambda a: work.submit_folder(work.saved_api(), a.folder_))
        else:
            f.set_defaults(run=lambda a: print(work.saved_api()(
                f"/api/lease/{json.loads((a.folder_ / 'lease.json').read_text())['lease']}/heartbeat", {})))
    sub.add_parser("status", help="your recent work").set_defaults(
        run=lambda a: print(json.dumps(work.saved_api()("/api/me"), indent=1)))
    k = sub.add_parser("backup", help="copy everything from the coordinator (project owner only)")
    k.add_argument("--server", required=True)
    k.add_argument("--folder", type=Path, required=True)
    k.add_argument("--publish", type=Path, metavar="GOLD", help="also renew the public download; reels in this folder of test cards stay out")
    k.add_argument("--places", type=Path, help="list of places made by `kartei places`, to decide between readings")
    k.add_argument("--groups", type=Path, help="list of Ortsgruppen made by `kartei groups`; needs --places")
    k.add_argument("--listed", type=Path, help="printed Ortsgruppen, a line each: name, Kreis and Gau with tabs between; needs --places")
    k.add_argument("--wiki", type=Path, help="places made by `kartei wiki-places`, asked last; needs --places")
    k.add_argument("--files", type=Path, help="denazification files made by `kartei files`, to link to")
    k.set_defaults(run=run_backup)
    k = sub.add_parser("restore", help="fill an empty coordinator from a backup (project owner only)")
    k.add_argument("--server", required=True)
    k.add_argument("--folder", type=Path, required=True)
    k.add_argument("--state", type=Path, help="a file in state/, instead of the newest")
    k.set_defaults(run=run_restore)
    j = sub.add_parser("judge", help="check submissions (project owner only)")
    j.add_argument("--server", required=True)
    j.add_argument("--once", action="store_true")
    j.add_argument("--add-reels", nargs="+", metavar="REEL")
    j.add_argument("--push-gold", action="store_true", help="activate fully checked test groups")
    j.add_argument("--setup-only", action="store_true")
    j.add_argument("--review", type=Path, metavar="FOLDER", help="also run the public review page; keep its questions and answers here")
    j.add_argument("--trusted", nargs="+", default=[], metavar="NAME", help="people whose answer on the review page counts alone")
    j.set_defaults(run=run_judge)
    for x in (b, j, q, y):
        x.add_argument("--books", type=Path, help="address book file made by `kartei books`")
        x.add_argument("--places", type=Path, help="list of places made by `kartei places`; needs --books")
        x.add_argument("--groups", type=Path, help="list of Ortsgruppen made by `kartei groups`; needs --places")
        x.add_argument("--listed", type=Path, help="printed Ortsgruppen, a line each: name, Kreis and Gau with tabs between; needs --places")
        x.add_argument("--wiki", type=Path, help="places made by `kartei wiki-places`, asked last; needs --places")
        x.add_argument("--files", type=Path, help="denazification files made by `kartei files`; needs --books")
    for x in (s, g, b, c, j):
        x.add_argument("--folder", type=Path, default=Path("gold"))
    for x in (q, v, y):
        x.add_argument("--folder", type=Path, default=Path("review"))
    args = p.parse_args()
    args.run(args)
