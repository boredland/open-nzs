"""Questions for people: only the fields on which the readers of a frame disagree.

  review/review.json        frames with an open main field, made by `kartei review-build`
  review/images             link to the frame images
  review/answers/<id>.json  one file per frame: what a person decided, and what they were shown

One person's answer settles a field. The values from the models are shown without model names
and in random order. Test reels are refused: here people see suggestions for the main fields.
"""

from __future__ import annotations

import json
import random
import time
from collections import defaultdict
from http.server import ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path

from . import gold, judge
from .fields import CORE, flags, normalise
from .order import Film

SETTLED = ("agreed", "supported")


def choices(readings: dict, seed: str) -> list[str]:
    """Different values that were read, each once."""
    seen = {}
    for contributor, value in readings.items():
        key = normalise(contributor[1], value)
        if key:
            seen.setdefault(key, value.strip())
    out = list(seen.values())
    random.Random(seed).shuffle(out)
    return out


def views(img, cards: int) -> list[list[float]]:
    """Where to look first for each card: its top part, as x0, y0, x1, y1 from 0 to 1."""
    import numpy as np

    h, w = img.shape[:2]
    if h <= w * 1.2:  # one small card
        return [[0, 0, 1, 0.75]] * cards
    out = []
    for i in range(cards):
        start, stop = (int(h * i / cards), int(h * (i + 1) / cards)) if cards > 1 else (0, h)
        dark = img[start:stop, int(w * 0.08):int(w * 0.6)] < 110
        dark[: int(h * 0.025)] = False  # shadow at the edge
        rows = np.convolve((dark.mean(axis=1) > 0.004).astype(int), np.ones(9), "same") >= 5
        top = int(np.argmax(rows)) if rows.any() else 0
        top = max(0, start + min(top, int((stop - start) * 0.6)) - int(h * 0.02))
        out.append([0, round(top / h, 4), 1, round(min(1, top / h + 0.24), 4)])
    return out


def questions(frame: str, result: dict) -> list[dict]:
    cards = []
    for i, card in enumerate(result["cards"]):
        fields = {}
        for f in CORE:
            if f not in card:
                continue
            c = card[f]
            fields[f] = {"open": c["status"] not in SETTLED, "value": c["value"],
                         "choices": choices({(u, f): v for u, v in c["readings"].items()}, f"{frame}{i}{f}")}
        film = card.get("nachname", {}).get("film")
        cards.append({"fields": fields} | ({"film": [film["after"]["surname"], film["before"]["surname"]]} if film else {}))
    return cards


def build(folder: Path, readings: list[Path], images: Path, test: Path, books=None) -> dict[str, int]:
    import cv2

    reels: dict = defaultdict(lambda: defaultdict(dict))
    for path in readings:
        for line in path.read_text().splitlines():
            r = json.loads(line)
            if "cards" in r:  # a model that read a frame twice counts once, with its last reading
                reels[r["reel"]][r["frame"]][r["family"]] = r["cards"][:4]
    if overlap := set(reels) & gold.reels_in(test):
        raise SystemExit(f"test reels cannot be reviewed: {', '.join(sorted(overlap)[:5])}")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "answers").mkdir(exist_ok=True)
    if not (folder / "images").exists():
        (folder / "images").symlink_to(images.resolve())
    index = folder / "review.json"
    # A frame that somebody has started stays as they saw it.
    rows = [r for r in (json.loads(index.read_text()) if index.exists() else [])
            if (folder / "answers" / f"{r['id']}.json").exists()]
    kept = {r["id"] for r in rows}
    for reel, frames in reels.items():
        numbers = sorted(frames)
        seen = [(fam, fam, {str(n): {"cards": frames[n][fam]} for n in numbers if fam in frames[n]})
                for fam in sorted({fam for f in frames.values() for fam in f})]
        film = Film(judge.surnames(judge.compare(numbers, seen)), True)
        for n, result in judge.compare(numbers, seen, books, film).items():
            name = f"{reel}-{n:05d}"
            if result["agreed"] or name in kept:
                continue
            cards = questions(name, result)
            for card, view, found in zip(cards, views(cv2.imread(str(folder / "images" / f"{name}.png"), 0), len(cards)), result["cards"]):
                card["view"] = view
                if "film" not in card and "nachname" in found and film.neighbours(n):
                    e = film.evidence(n)
                    card["film"] = [e["after"]["surname"], e["before"]["surname"]]
            rows.append({"id": name, "reel": reel, "frame": n, "cards": cards})
    # Frames that need one answer first: they finish the most images.
    rows.sort(key=lambda r: (sum(f["open"] for c in r["cards"] for f in c["fields"].values()), r["id"]))
    gold.write_json(index, rows)
    return {"images": len(rows), "questions": sum(f["open"] for r in rows for c in r["cards"] for f in c["fields"].values())}


class Store:
    def __init__(self, folder: Path):
        self.folder = folder
        self.rows = {r["id"]: r for r in json.loads((folder / "review.json").read_text())}
        (folder / "answers").mkdir(exist_ok=True)

    def answers(self, name: str) -> dict:
        p = self.folder / "answers" / f"{name}.json"
        return json.loads(p.read_text()) if p.exists() else {"fields": {}, "no_card": []}

    def save(self, name: str, data: dict) -> dict[str, str]:
        """Keep one decision. Returns why a value is implausible instead, unless it is confirmed."""
        cards, card, field = self.rows[name]["cards"], data.get("card"), data.get("field")
        if type(card) is not int or not 0 <= card < len(cards):
            raise ValueError("no such card")
        now = self.answers(name)
        if data.get("no_card"):
            now["no_card"] = sorted({*now["no_card"], card})
        else:
            value = data.get("value")
            if field not in CORE or not isinstance(value, str) or len(value) > 200:
                raise ValueError("bad answer")
            value = value.strip()
            if (odd := flags({field: value}) if value and value != "[unclear]" else {}) and not data.get("confirmed"):
                return odd
            asked = cards[card]["fields"].get(field, {})
            now["no_card"] = [c for c in now["no_card"] if c != card]
            now["fields"][f"{card}.{field}"] = {
                "value": value, "shown": asked.get("choices", []), "was": asked.get("value"),
                "saved": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        gold.write_json(self.folder / "answers" / f"{name}.json", now)
        return {}


def make_server(folder: Path, port: int) -> ThreadingHTTPServer:
    store = Store(folder)
    page = (files("kartei") / "review.html").read_bytes()

    class Handler(gold.LocalHandler):
        def target(self, prefix):
            name = self.path.removeprefix(prefix)
            return name if self.path.startswith(prefix) and name in store.rows else None

        def do_GET(self):
            if not self.allowed():
                return
            if self.path == "/":
                self.send(200, page, "text/html; charset=utf-8")
            elif self.path == "/api/list":
                self.send(200, [r | {"answers": store.answers(r["id"])} for r in store.rows.values()])
            elif name := self.target("/image/"):
                self.send(200, (folder / "images" / f"{name}.png").read_bytes(), "image/png")
            else:
                self.send(404, {"error": "not found"})

        def do_POST(self):
            if not self.allowed():
                return
            name, data = self.target("/api/answer/"), self.posted()
            if data is None:
                return
            if not name:
                return self.send(404, {"error": "not found"})
            try:
                odd = store.save(name, data)
            except ValueError as e:
                return self.send(400, {"error": str(e)})
            self.send(200, {"saved": not odd, "flags": odd})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
