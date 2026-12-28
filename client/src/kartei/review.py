"""Questions for people: only the fields on which the readers of a frame disagree.

  review/review.json        all frames with their open and settled main fields, made by `kartei review-build`
  review/images             link to the frame images
  review/answers/<id>.json  one file per frame: what a person decided, and what they were shown

One person's answer settles a field. The values from the models are shown without model names
and in random order. Test reels are refused: here people see suggestions for the main fields.
"""

from __future__ import annotations

import hashlib
import json
import random
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path

from . import gold, judge
from .fields import CORE, flags, normalise
from .order import Film

SETTLED = ("agreed", "supported", "arbitrated")
# The arbiter was wrong too often on member numbers, mostly where stamps overlap.
ARBITRATED = ("nachname", "vorname", "geb_datum")


class Arbiter:
    """A stronger model that read the open frames blind (`arbiter.jsonl` in the review folder).

    It settles a disputed field only if it reads what another reader read as well. A surname must
    also fit its place on film, and a birth date must be plausible. All else is left to a person."""

    def __init__(self, folder: Path):
        path = folder / "arbiter.jsonl"
        rows = [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
        self.rows = {(r["reel"], r["frame"]): r for r in rows if "cards" in r}

    def decide(self, reel: str, results: dict[int, dict], film: Film) -> dict[int, dict]:
        return {n: self._frame(self.rows[reel, n], n, r, film) if (reel, n) in self.rows and not r["agreed"] else r
                for n, r in results.items()}

    @staticmethod
    def _frame(own: dict, n: int, result: dict, film: Film) -> dict:
        if len(own["cards"]) != len(result["cards"]):
            return result
        # Pair with what most readers saw, in case the two cards were read in another order.
        seen = [{f: max(v, key=v.count) for f, c in card.items()
                 if (v := [x for x in c["readings"].values() if x])} for card in result["cards"]]
        cards = []
        for card, (_, mine) in zip(result["cards"], gold.pair_cards(seen, own["cards"])):
            card = dict(card)
            for f in ARBITRATED:
                value = mine.get(f) or ""
                if f not in card or card[f]["status"] in SETTLED or not value or "[unclear]" in value:
                    continue
                others = {normalise(f, v) for v in card[f]["readings"].values() if v and "[unclear]" not in v}
                if normalise(f, value) not in others - {None} or flags({f: value}):
                    continue
                if f == "nachname" and film.fits(n, value) is False:
                    continue
                card[f] = card[f] | {"status": "arbitrated", "value": value.strip(), "by": own["model"]}
            cards.append(card)
        agreed = all(c.get(f, {}).get("status", "agreed") in SETTLED for c in cards for f in CORE)
        return {"agreed": agreed, "cards": cards}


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
            fields[f] = {"open": c["status"] not in SETTLED, "value": c["value"], **({"by": c["by"]} if c["status"] == "arbitrated" else {}),
                         "choices": choices({(u, f): v for u, v in c["readings"].items()}, f"{frame}{i}{f}")}
        film = card.get("nachname", {}).get("film")
        cards.append({"fields": fields} | ({"film": [film["after"]["surname"], film["before"]["surname"]]} if film else {}))
    return cards


def add_choices(result: dict, more: dict) -> dict:
    """Offer values from readings the coordinator does not have. What is open stays its decision."""
    if len(result["cards"]) != len(more["cards"]):
        return result
    cards = []
    for card, extra in zip(result["cards"], more["cards"]):
        def values(c, f):
            return {normalise(f, v) for v in c.get(f, {}).get("readings", {}).values()} - {None}
        if any(values(card, f) & values(extra, f) for f in CORE):  # the same card
            card = card | {f: card[f] | {"readings": card[f]["readings"] | {("more", u): v for u, v in extra[f]["readings"].items()}}
                           for f in CORE if f in card and f in extra}
        cards.append(card)
    return result | {"cards": cards}


def on_coordinator(api, reel: str, frames: list[int], books, arbiter: Arbiter) -> tuple[Film, dict[int, dict], set[int]]:
    """Surnames, comparisons and waiting frames of a reel as the coordinator has them now."""
    film, cache, results = Film([tuple(x) for x in api(f"/admin/names/{reel}")], True), {}, {}
    waiting = api(f"/admin/people/{reel}")
    for group in waiting + api(f"/admin/closed/{reel}", {"frames": frames}):
        numbers, readings = judge.fetch(api, group, cache)
        results |= arbiter.decide(reel, judge.compare(numbers, readings, books, film), film)
    return film, results, {f["frame"] for g in waiting for f in g["frames"]}


def ask_more(row: dict, result: dict, answers: dict) -> None:
    """Open the fields of a started frame that the coordinator still needs. What was asked stays."""
    now = questions(row["id"], result)
    if len(now) != len(row["cards"]):
        return
    for i, (card, new) in enumerate(zip(row["cards"], now)):
        for f, q in new["fields"].items():
            if q["open"] and i not in answers["no_card"] and f"{i}.{f}" not in answers["fields"]:
                card["fields"][f] = q


def build(folder: Path, readings: list[Path], images: Path, test: Path, books=None, api=None) -> dict[str, int]:
    """Collect the questions. With `api` they are what the coordinator still has open."""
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
        results = {f"{reel}-{n:05d}": (n, r) for n, r in judge.compare(numbers, seen, books, film).items() if r["cards"]}
        if api:
            film, there, waiting = on_coordinator(api, reel, numbers, books, Arbiter(folder))
            for name, (n, mine) in list(results.items()):
                if n in there:
                    results[name] = n, add_choices(there[n], mine)
            for row in rows:
                if row["reel"] == reel and row["frame"] in waiting and row["id"] in results:
                    answers = json.loads((folder / "answers" / f"{row['id']}.json").read_text())
                    ask_more(row, results[row["id"]][1], answers)
        todo = [name for name in results if name not in kept]
        with ThreadPoolExecutor(6) as pool:
            starts = pool.map(lambda name: views(cv2.imread(str(folder / "images" / f"{name}.png"), 0),
                                                 len(results[name][1]["cards"])), todo)
            for name, view in zip(todo, starts):
                n, result = results[name]
                cards = questions(name, result)
                for card, v in zip(cards, view):
                    card["view"] = v
                    if "film" not in card and film.neighbours(n):
                        e = film.evidence(n)
                        card["film"] = [e["after"]["surname"], e["before"]["surname"]]
                rows.append({"id": name, "reel": reel, "frame": n, "cards": cards})
    # Frames that need one answer first: they finish the most images.
    # Finished frames are kept too, so that mistakes found later can be corrected.
    def opened(row: dict) -> int:
        return sum(f["open"] for c in row["cards"] for f in c["fields"].values())

    rows.sort(key=lambda r: (opened(r), r["id"]))
    gold.write_json(index, rows)
    return {"images": sum(opened(r) > 0 for r in rows), "questions": sum(map(opened, rows)), "finished": sum(not opened(r) for r in rows)}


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


def decided(row: dict, answers: dict) -> list[dict | None] | None:
    """Main fields per card as {field: (value, by a person)}, None for what is no card front.

    None instead of the list while a question of the frame is still open."""
    out: list[dict | None] = []
    for i, card in enumerate(row["cards"]):
        if i in answers["no_card"]:
            out.append(None)
            continue
        fields = {}
        for f in CORE:
            if given := answers["fields"].get(f"{i}.{f}"):
                fields[f] = (given["value"], True)
            elif (asked := card["fields"].get(f)) and asked["open"]:
                return None
            elif asked:
                fields[f] = (asked["value"], False)
        out.append(fields)
    return out


def training_rows(folder: Path):
    """Frames with every question answered. Values that models agreed on are used as they are."""
    store = Store(folder)
    for name, row in store.rows.items():
        answers = store.answers(name)
        cards = decided(row, answers)
        if not cards or not (answers["fields"] or answers["no_card"]):
            continue
        fixes = [{"card": int(i), "field": f, "model": shown, "human": given["value"]}
                 for key, given in answers["fields"].items() for i, f in [key.split(".")]
                 if int(i) not in answers["no_card"]
                 for shown in given["shown"] if normalise(f, shown) != normalise(f, given["value"])]
        # What only the arbiter decided is not sure enough to learn from.
        unsure = {f for i, c in enumerate(row["cards"]) if i not in answers["no_card"] for f, q in c["fields"].items()
                  if "by" in q and f"{i}.{f}" not in answers["fields"]}
        yield {"image": str((folder / "images" / f"{name}.png").resolve()), "reel": row["reel"], "frame": row["frame"],
               "by": "", "fields": [f for f in CORE if f not in unsure], "corrections": fixes,
               "answer": {"cards": [{f: v for f, (v, _) in c.items() if v and f not in unsure} for c in cards if c]}}


def overlay(result: dict, row: dict, answers: dict, by: str) -> dict | None:
    """The comparison of a frame with a person's answers put in, or None if they do not fit together."""
    if len(result["cards"]) != len(row["cards"]):
        return None
    cards = []
    for i, (card, asked) in enumerate(zip(result["cards"], row["cards"])):
        if i in answers["no_card"]:
            continue
        # The same card? Then the readers' values for it are the ones the person was shown.
        same = [f for f in CORE if f in card and {normalise(f, v) for v in card[f]["readings"].values()}
                & {normalise(f, v) for v in asked["fields"].get(f, {}).get("choices", [])} - {None}]
        if not same:
            return None
        card = dict(card)
        for f in CORE:
            if (given := answers["fields"].get(f"{i}.{f}")) is not None:
                value = given["value"]
                card[f] = {"readings": card.get(f, {}).get("readings", {}), "by": by, "saved": given["saved"],
                           "status": "unreadable" if value == "[unclear]" else "checked",
                           "value": None if value == "[unclear]" else value}
        if any(card.get(f, {}).get("status", "checked") not in (*SETTLED, "checked", "unreadable") for f in CORE):
            return None
        cards.append(card)
    return {"agreed": True, "cards": cards}


def submit(api, folder: Path, by: str, books=None) -> dict[str, int]:
    """Hand a person's answers to the coordinator: for frames that wait for a person and, as
    corrections, for finished ones. An answer that was handed in before is not sent again.

    Every answer also tells more about the order on film. Waiting frames that nobody has started
    and that need no person any more are finished as in the final check."""
    store = Store(folder)
    answers = {name: store.answers(name) for name in store.rows}
    started = {name for name, a in answers.items() if a["fields"] or a["no_card"]}
    ready: dict[str, dict[int, str]] = defaultdict(dict)
    partly = 0
    for name, r in store.rows.items():
        if name not in started:
            continue
        if decided(r, answers[name]) is None:
            partly += 1
        else:
            ready[r["reel"]][r["frame"]] = name
    count = {"answered": sum(map(len, ready.values())), "partly": partly, "settled": 0, "alone": 0, "arbitrated": 0, "corrected": 0, "do_not_fit": 0}
    cache: dict = {}
    arbiter = Arbiter(folder)
    for reel in sorted({r["reel"] for r in store.rows.values()}):
        frames = ready.get(reel, {})
        film = Film([tuple(x) for x in api(f"/admin/names/{reel}")], True)
        versions = {n: hashlib.sha256(json.dumps(answers[name], sort_keys=True).encode()).hexdigest()[:16]
                    for n, name in frames.items()}
        waiting = [("settled", g) for g in api(f"/admin/people/{reel}")]
        finished = [("corrected", g) for g in api(f"/admin/closed/{reel}", {"frames": sorted(frames)})]
        for what, group in waiting + finished:
            todo = {f["frame"] for f in group["frames"]
                    if f["frame"] in frames and f.get("version") != versions[f["frame"]]}
            if not todo:
                continue
            numbers, readings = judge.fetch(api, group, cache)
            compared = arbiter.decide(reel, judge.compare(sorted(todo), readings, books, film), film)
            closed = {n: frame for n, result in compared.items()
                      if (frame := overlay(result, store.rows[frames[n]], answers[frames[n]], answers[frames[n]].get("by", by)))}
            count["do_not_fit"] += len(todo) - len(closed)
            if not closed:
                continue
            body = {"names": [(n, c["nachname"]["value"]) for n, f in closed.items() for c in f["cards"]
                              if c.get("nachname", {}).get("value")],
                    "checked": [(n, versions[n]) for n in closed], "result": {"reel": reel, "frames": closed}}
            if what == "settled":
                api(f"/admin/settle/{group['id']}", body | {"open": [n for n in numbers if n not in closed]})
            else:
                api(f"/admin/correct/{group['id']}", body)
            count[what] += len(closed)
        film = Film([tuple(x) for x in api(f"/admin/names/{reel}")], True)
        for group in api(f"/admin/people/{reel}"):
            numbers, readings = judge.fetch(api, group, cache)
            good = {n: r for n, r in arbiter.decide(reel, judge.compare(numbers, readings, books, film), film).items()
                    if r["agreed"] and f"{reel}-{n:05d}" not in started}
            if good:
                api(f"/admin/settle/{group['id']}", {"open": [n for n in numbers if n not in good], "final": True,
                    "names": judge.surnames(good), "result": {"reel": reel, "frames": good}})
                count["alone"] += len(good)
                count["arbitrated"] += sum(any(f["status"] == "arbitrated" for c in r["cards"] for f in c.values())
                                           for r in good.values())
    return count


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
