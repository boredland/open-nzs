"""Hand-checked cards: sampling, the local labelling page, scoring, training export.

There are two kinds of folder, and they never mix:
  test   (gold/)      measures models and volunteers. Private, never trained on.
  train  (training/)  corrections for training a model. Its reels never overlap
                      with the test reels, because one clerk often filled a whole
                      run of cards and a model could learn that handwriting.

  gold/purpose              "test" or "train"
  gold/sample.json          which frames were drawn
  gold/images/<id>.png      cropped 300 dpi frames
  gold/readings.jsonl       optional model readings; suggestions on the page (main fields: training only)
  gold/labels/<id>.json     one file per checked frame
"""

from __future__ import annotations

import csv
import json
import os
import random
import re
import time
import zlib
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from itertools import permutations
from pathlib import Path

from .fields import CORE, FIELDS, flags, normalise

STATUSES = ("ok", "no_card")


def write_json(path: Path, data) -> None:
    """Replace a file in one step, so a crash never leaves half a label."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    os.replace(tmp, path)


# --- sampling ---------------------------------------------------------------


def _sample_reel(reel: str, want: int, seed: int, images: str) -> list[dict]:
    import cv2
    import pypdfium2

    from . import imaging
    from .nara import HttpRangeFile, reel_url

    pdf = pypdfium2.PdfDocument(HttpRangeFile(reel_url(reel)))
    order = list(range(9, len(pdf) + 1))  # the first 8 frames are film headers
    random.Random(seed).shuffle(order)
    out = []
    for n in order[:60]:
        if len(out) == want:
            break
        f = imaging.analyse(imaging.render(pdf, n, imaging.DETECT_DPI))
        if f.kind != "front":
            continue
        name = f"{reel}-{n:05d}"
        img = imaging.crop(imaging.render(pdf, n, imaging.READ_DPI), f.crop)
        cv2.imwrite(str(Path(images) / f"{name}.png"), img)
        out.append({"id": name, "reel": reel, "frame": n})
    return out


def purpose(folder: Path) -> str:
    """Folders without a marker count as test, the kind that must not leak."""
    p = folder / "purpose"
    return p.read_text().strip() if p.exists() else "test"


def reels_in(folder: Path) -> set[str]:
    index = folder / "sample.json"
    return {r["reel"] for r in json.loads((index if index.exists() else folder / "review.json").read_text())}


def sample(folder: Path, reels_csv: Path, count: int, per_reel: int = 4,
           kind: str = "test", avoid: Path | None = None) -> None:
    """Draw frames from random reels, half from each card file."""
    if kind == "train" and avoid is None:
        raise SystemExit("training cards need --avoid <test folder> so the two never overlap")
    if folder.exists() and (folder / "sample.json").exists() and purpose(folder) != kind:
        raise SystemExit(f"{folder} already holds {purpose(folder)} cards")
    blocked = reels_in(avoid) if avoid else set()
    folder.mkdir(exist_ok=True)
    (folder / "purpose").write_text(kind + "\n")
    (folder / "images").mkdir(exist_ok=True)
    (folder / "labels").mkdir(exist_ok=True)
    index = folder / "sample.json"
    rows = json.loads(index.read_text()) if index.exists() else []
    used = {r["reel"] for r in rows} | blocked
    with reels_csv.open() as f:
        reels = [r["reel"] for r in csv.DictReader(f) if r["reel"] not in used]
    rng = random.SystemRandom()
    picked = []
    for series in ("MFKL", "MFOK"):
        have = sum(series in r["reel"] for r in rows)
        need = max(0, count // 2 - have)
        pool = [r for r in reels if series in r]
        picked += rng.sample(pool, min(len(pool), -(-need // per_reel)))
    with ProcessPoolExecutor(3) as pool:  # few connections: NARA throttles
        jobs = {
            pool.submit(_sample_reel, r, per_reel, rng.randrange(1 << 30), str(folder / "images")): r
            for r in picked
        }
        for job in as_completed(jobs):
            try:
                rows += job.result()
            except Exception as e:
                print(f"  {jobs[job]}: skipped ({type(e).__name__}: {e})")
                continue
            write_json(index, rows)
            print(f"  {len(rows)} cards ({jobs[job]})", flush=True)
    rng.shuffle(rows)  # neighbours in the list should not be neighbours on film
    write_json(index, rows)


# --- labelling page ---------------------------------------------------------


def clean_label(data: dict) -> dict:
    """Validate what the page sent. Raises ValueError."""
    status, cards = data.get("status"), data.get("cards", [])
    if status not in STATUSES or not isinstance(cards, list) or len(cards) > 4:
        raise ValueError("bad label")
    out = []
    for card in cards:
        if not isinstance(card, dict):
            raise ValueError("bad card")
        out.append({k: str(card[k]).strip()[:200] for k in FIELDS if str(card.get(k) or "").strip()})
    while out and not out[-1]:  # a second form left blank
        out.pop()
    if status == "ok" and not out:
        raise ValueError("no fields filled in; use 'No card' if there is none")
    return {"status": status, "cards": out if status == "ok" else [],
            "by": str(data.get("by", ""))[:60], "note": str(data.get("note", ""))[:500]}


class Store:
    def __init__(self, folder: Path):
        self.folder = folder
        self.rows = json.loads((folder / "sample.json").read_text())
        self.ids = {r["id"] for r in self.rows}
        (folder / "labels").mkdir(exist_ok=True)

    def label(self, name: str) -> dict | None:
        p = self.folder / "labels" / f"{name}.json"
        return json.loads(p.read_text()) if p.exists() else None

    def readings(self, name: str) -> list[list[dict]]:
        """Suggestions for the page, without model names so nobody favours a model.

        Test cards get none for the main fields: a suggested value steers the person
        towards the very models that the card is meant to measure."""
        hidden = () if purpose(self.folder) == "train" else (*CORE, "nsdap_mitgl_nr_alt")
        out = []
        p = self.folder / "readings.jsonl"
        for line in p.read_text().splitlines() if p.exists() else []:
            r = json.loads(line)
            if f"{r['reel']}-{r['frame']:05d}" == name and r.get("cards"):
                out.append([{k: v for k, v in c.items() if k not in hidden} for c in r["cards"]])
        random.Random(name).shuffle(out)
        return out

    def save(self, name: str, data: dict) -> dict:
        label = clean_label(data)
        # What the person saw, so each correction (model said X, card says Y) is kept.
        # Someone who once saw suggestions has seen them, also when correcting later.
        before = (self.label(name) or {}).get("shown", [])
        label["shown"] = before if purpose(self.folder) != "train" and before else self.readings(name)
        label["saved"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        write_json(self.folder / "labels" / f"{name}.json", label)
        return label


def book_hints(store: Store, name: str, books) -> list[dict]:
    """Address book matches for a training card. Never for a test card: they show the surname."""
    if books is None or purpose(store.folder) != "train":
        return []
    lists = [r[:4] for r in store.readings(name)]
    longest = max(lists, key=len, default=[])
    hits = []
    for people in zip(*([c for _, c in pair_cards(longest, r)] for r in lists)) if longest else []:
        hits += books.find([c for c in people if c])[:4]
    return hits


class LocalHandler(BaseHTTPRequestHandler):
    """A page for this computer only."""

    def log_message(self, *a):
        pass

    def send(self, code, data, kind="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self) -> bool:
        # Stops other websites from reaching this server through the browser.
        host = self.headers.get("Host", "").rsplit(":", 1)[0]
        if host in ("127.0.0.1", "localhost"):
            return True
        self.send(403, {"error": "local use only"})
        return False

    def posted(self) -> dict | None:
        """The JSON object that was sent, or None after answering with an error."""
        size = int(self.headers.get("Content-Length") or 0)
        if self.headers.get("Content-Type") == "application/json" and size <= 100_000:
            try:
                data = json.loads(self.rfile.read(size))
                if isinstance(data, dict):
                    return data
            except ValueError:
                pass
        self.send(400, {"error": "bad request"})
        return None


def make_server(folder: Path, port: int, books=None) -> ThreadingHTTPServer:
    store = Store(folder)
    page = (files("kartei") / "label.html").read_bytes()

    class Handler(LocalHandler):
        def target(self, prefix):
            name = self.path.removeprefix(prefix)
            return name if self.path.startswith(prefix) and name in store.ids else None

        def do_GET(self):
            if not self.allowed():
                return
            if self.path == "/":
                self.send(200, page, "text/html; charset=utf-8")
            elif self.path == "/api/list":
                self.send(200, [{"id": r["id"], "done": store.label(r["id"]) is not None}
                                for r in store.rows])
            elif name := self.target("/api/card/"):
                self.send(200, {"label": store.label(name), "readings": store.readings(name),
                                "books": book_hints(store, name, books)})
            elif name := self.target("/image/"):
                self.send(200, (folder / "images" / f"{name}.png").read_bytes(), "image/png")
            else:
                self.send(404, {"error": "not found"})

        def do_POST(self):
            if not self.allowed():
                return
            name, data = self.target("/api/card/"), self.posted()
            if data is None:
                return
            if not name:
                return self.send(404, {"error": "not found"})
            try:
                found = [flags(c) for c in clean_label(data)["cards"]]
                if any(found) and not data.get("confirmed"):
                    return self.send(200, {"saved": False, "flags": found})
                store.save(name, data)
            except (ValueError, AttributeError) as e:
                return self.send(400, {"error": str(e)})
            self.send(200, {"saved": True})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


# --- training export --------------------------------------------------------


def export_training(folders: list[Path], test: Path, out: Path) -> dict[str, int]:
    """Write image/answer pairs in the reader's own output format.

    Takes folders of fully checked cards and of settled fields (`kartei review`). `fields`
    names what an answer covers: a field that is not listed was not asked, not empty.
    Validation cards come from other reels than training cards."""
    from . import review

    rows = []
    for folder in folders:
        settled = (folder / "review.json").exists()
        if not settled and purpose(folder) != "train":
            raise SystemExit(f"{folder} holds test cards; training on them would make scores meaningless")
        if overlap := reels_in(folder) & reels_in(test):
            raise SystemExit(f"reels in both folders: {', '.join(sorted(overlap)[:5])}")
        rows += review.training_rows(folder) if settled else training_rows(folder)
    # A fully checked frame says more than one of which only some fields were settled.
    best = {}
    for r in sorted(rows, key=lambda r: len(r["fields"])):
        best[r["reel"], r["frame"]] = r
    out.mkdir(parents=True, exist_ok=True)
    counts = {"train": 0, "validation": 0, "corrected_fields": 0}
    files_ = {k: (out / f"{k}.jsonl").open("w") for k in ("train", "validation")}
    for _, r in sorted(best.items()):
        # Stable split by reel: a reel keeps its side when more cards are added.
        split = "validation" if zlib.crc32(r["reel"].encode()) % 10 == 0 else "train"
        files_[split].write(json.dumps(r, ensure_ascii=False) + "\n")
        counts[split] += 1
        counts["corrected_fields"] += len(r["corrections"])
    for f in files_.values():
        f.close()
    return counts


def training_rows(folder: Path):
    store = Store(folder)
    for r in store.rows:
        label = store.label(r["id"])
        if not label:
            continue
        fixes = []
        for shown in label.get("shown", []) if label["cards"] else []:
            for i, (truth, read) in enumerate(pair_cards(label["cards"], shown[:4])):
                fixes += [{"card": i, "field": f, "model": read[f], "human": truth.get(f, "")}
                          for f in FIELDS if read.get(f) and not same(f, truth, read)]
        yield {"image": str((folder / "images" / f"{r['id']}.png").resolve()),
               "reel": r["reel"], "frame": r["frame"], "by": label.get("by", ""), "fields": list(FIELDS),
               "answer": {"cards": label["cards"]}, "corrections": fixes}


# --- scoring ----------------------------------------------------------------


def same(field: str, a: dict, b: dict) -> bool:
    return normalise(field, a.get(field)) == normalise(field, b.get(field))


def pair_cards(truth: list[dict], read: list[dict]) -> list[tuple[dict, dict]]:
    """Match cards on a frame by content, so a swapped order is not an error."""
    read = read + [{}] * (len(truth) - len(read))
    best = max(permutations(read, len(truth)),
               key=lambda p: sum(same(f, t, r) for t, r in zip(truth, p) for f in FIELDS))
    return list(zip(truth, best))


def score(folder: Path) -> dict[str, dict[str, tuple[int, int]]]:
    """Per model and field: (right, checked). Fields marked unclear by the human
    are left out; a value invented for an empty field counts as wrong."""
    store = Store(folder)
    result: dict = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    path = folder / "readings.jsonl"
    for line in path.read_text().splitlines() if path.exists() else []:
        r = json.loads(line)
        label = store.label(f"{r['reel']}-{r['frame']:05d}")
        if not label or label["status"] != "ok" or "error" in r:
            continue
        for truth, read in pair_cards(label["cards"], r["cards"][:4]):
            for f in FIELDS:
                if re.search(r"\[unclear\]", truth.get(f, ""), re.I):
                    continue
                if not truth.get(f) and not read.get(f):
                    continue  # agreeing on an empty field would inflate the score
                cell = result[r["model"]][f]
                cell[0] += same(f, truth, read)
                cell[1] += 1
    return {m: {f: tuple(c) for f, c in fs.items()} for m, fs in result.items()}
