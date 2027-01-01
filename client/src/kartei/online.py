"""Questions for volunteers on the public review page.

The judge runs `sync` now and then. It puts images that wait for a person on the page, collects
the answers and hands the settled ones to the coordinator. The folder holds what was asked and
decided, in the same form as for `kartei review`:

  review.json, answers/   as in review.py; each answer file names the people behind it ("by")
  arbiter.jsonl           optional, readings of a stronger model

  corrections.json        questions made from corrections that people suggested in the viewer

An answer counts once two people gave the same one. People named in `trusted` decide alone.
"""

from __future__ import annotations

import base64
import json
import random
import time
from collections import Counter
from pathlib import Path

import pypdfium2

from . import backup, gold, imaging, review
from .fields import CORE, FIELDS, NOTES, normalise
from .nara import HttpRangeFile, reel_url

PER_ROUND = 40  # new images each time, so that checking other work does not wait long
SUGGESTIONS = 10  # suggestions made into questions each time
MOST = 5  # people asked about one image before it is left to a trusted person


def asked(row: dict) -> list[tuple[int, str]]:
    return [(i, f) for i, c in enumerate(row["cards"]) for f in FIELDS + NOTES if c["fields"].get(f, {}).get("open")]


def same(field: str, value: str) -> str:
    """Two answers are the same if these are."""
    return value if value in ("", "[unclear]") else normalise(field, value) or value.casefold()


def settle(row: dict, given: list[dict], trusted: set[str]) -> tuple[dict | None, list[str]]:
    """What the people agree on, as an answer file, and who contributed to it. None if something is still open."""
    if own := [a for a in given if a["handle"].lower() in trusted]:
        last = own[-1]["user"]
        given, enough = [a for a in own if a["user"] == last], 1
    else:
        enough = 2
    people = {a["user"] for a in given}
    fields, no_card, right = {}, [], []
    # A correction may be about the spelling alone ("Weiss" or "Weiß"), so there every letter counts.
    alike = (lambda f, value: value.strip()) if row.get("correction") else same

    def winner(votes: dict[str, str]) -> str | None:
        top = Counter(votes.values()).most_common(2)
        return top[0][0] if top and top[0][1] >= enough and (len(top) == 1 or top[1][1] < top[0][1]) else None

    for i in sorted({i for i, _ in asked(row)}):
        here = [a for a in given if a["card"] == i]
        gone = {a["user"] for a in here if a["field"] == ""}
        what = winner({u: "gone" if u in gone else "card" for u in people})
        if what is None:
            return None, []
        if what == "gone":
            no_card.append(i)
            right.append(gone)
            continue
        for f in (f for k, f in asked(row) if k == i):
            votes = {a["user"]: a for a in here if a["field"] == f}
            best = winner({u: alike(f, a["value"]) for u, a in votes.items()})
            if best is None:
                return None, []
            agree = [a for a in votes.values() if alike(f, a["value"]) == best]
            q = row["cards"][i]["fields"][f]
            fields[f"{i}.{f}"] = {
                "value": Counter(a["value"] for a in agree).most_common(1)[0][0], "shown": q["choices"], "was": q["value"],
                "saved": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(max(a["at"] for a in agree) / 1000))}
            right.append({a["user"] for a in agree})
    credit = sorted(set.intersection(*right)) if right else []
    names = sorted({a["handle"] for a in given if any(a["user"] in r for r in right)}, key=str.lower)
    return {"fields": fields, "no_card": no_card, "by": " + ".join(names)}, credit


def picture(img) -> str:
    import cv2

    ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
    assert ok
    return base64.b64encode(jpg.tobytes()).decode()


def published(api, reel: str, frame: int, places=None) -> tuple[dict, dict] | None:
    """The group of a finished image and its newest result, which is what the viewer shows."""
    for group in api(f"/admin/closed/{reel}", {"frames": [frame]}):
        files = [k for k, _ in api(f"/admin/files?prefix=compared/{group['id']}-")["files"]]
        for key in sorted(files, key=lambda k: backup.age(k.rsplit("/", 1)[1]), reverse=True):
            result = api(f"/admin/file?key={key}")["frames"].get(str(frame))
            if result:
                for card in result["cards"] if places else ():
                    places.settle(card)
                return (group, result) if result["agreed"] else None
    return None


def apply(api, row: dict, answer: dict, places=None, akten=None) -> bool:
    """Put what people decided about one field into the published result. All else stays as it is."""
    reel, frame, (i, f) = row["reel"], row["frame"], asked(row)[0]
    now = published(api, reel, frame, places)
    if not now or len(now[1]["cards"]) != len(row["cards"]):
        return False
    group, cards = now[0], [dict(c) for c in now[1]["cards"]]
    given = answer["fields"][f"{i}.{f}"]
    unclear = given["value"] == "[unclear]"
    cards[i][f] = {"readings": cards[i].get(f, {}).get("readings", {}), "by": answer["by"], "saved": given["saved"],
                   "status": "unreadable" if unclear else "checked", "value": None if unclear else given["value"]}
    # The version tells `review.submit` whether answers it holds are new. They are not, so it must stay.
    version = group["frames"][0].get("version") or f"correction-{row['id']}"
    api(f"/admin/correct/{group['id']}", {
        "names": [(frame, c["nachname"]["value"]) for c in cards if c.get("nachname", {}).get("value")],
        "checked": [(frame, version)], "result": {"reel": reel, "frames": {frame: {"agreed": True, "cards": cards}}}})
    api(f"/admin/search/{reel}", {"from": frame, "to": frame, "cards": [backup.found(frame, n, c, akten and akten.find(c)) for n, c in enumerate(cards, 1)]})
    return True


def offers(field: str, now: str | None, new: list[str], readings: list[str | None], seed: str) -> list[str]:
    """What people can choose from: the value on show and the new ones as they are written, then what readers saw
    besides. Nobody is told which is which."""
    out = list(dict.fromkeys(v.strip() for v in (now, *new) if v and v.strip() and "[unclear]" not in v))
    known = {normalise(field, v) for v in out} | {None}
    for v in readings:
        if (key := normalise(field, v)) not in known:
            known.add(key)
            out.append(v.strip())
    out = out[:9]  # as many as the page shows
    random.Random(seed).shuffle(out)
    return out


class Corrections:
    """Suggestions from the viewer: each becomes a question of its own, and changes the card once people agree."""

    def __init__(self, api, folder: Path, places=None, akten=None):
        self.api, self.index, self.places, self.akten = api, folder / "corrections.json", places, akten
        self.rows = {r["id"]: r for r in json.loads(self.index.read_text())} if self.index.exists() else {}

    def keep(self) -> None:
        gold.write_json(self.index, list(self.rows.values()))

    def decide(self, items: list[dict], trusted: set[str]) -> int:
        count = 0
        for item in items:
            row = self.rows.get(item["id"])
            if not row or row.get("closed"):
                continue
            answer, credit = settle(row, item["answers"], trusted)
            if not answer:
                want = min(len({a["user"] for a in item["answers"]}) + 1, MOST)
                if want > item["need"]:
                    self.api(f"/admin/review/{item['id']}/need", {"need": want})
                continue
            fits = apply(self.api, row, answer, self.places, self.akten)
            self.api(f"/admin/review/{item['id']}/close", {"credits": credit if fits else []})
            row["closed"], row["answer"] = True, answer
            self.keep()
            print(f"  correction: {item['id']} " + ("decided" if fits else "does not fit any more"), flush=True)
            count += 1
        return count

    def ask(self, hidden: set[str]) -> int:
        """Put new suggestions on the page. One whose scan does not load waits for another round."""
        new, films, done, failed = self.api("/admin/suggestions"), {}, 0, 0
        random.shuffle(new)  # so that some that keep failing do not block the others
        for s in new[:SUGGESTIONS]:
            reel, frame, card, f = s["reel"], s["frame"], s["card"], s["field"]
            name = f"{reel}-{frame:05d}.{time.time_ns() // 1_000_000}"
            question = {"id": name, "reel": reel, "frame": frame, "card": card, "field": f}
            now = None if reel in hidden else published(self.api, reel, frame, self.places)
            if not now or not 1 <= card <= len(now[1]["cards"]):
                self.api("/admin/suggestions", question | {"cards": None})
                done += 1
                continue
            group, result = now
            try:
                if reel not in films:
                    films[reel] = pypdfium2.PdfDocument(HttpRangeFile(reel_url(reel)))
                img = imaging.crop(imaging.render(films[reel], frame, imaging.READ_DPI), group["frames"][0]["crop"])
            except Exception as e:
                print(f"  correction: the scan of {reel} {frame} did not load, trying again later: {type(e).__name__}: {e}", flush=True)
                films.pop(reel, None)
                failed += 1
                if failed == 2:  # the archive seems to be down
                    break
                continue
            old = result["cards"][card - 1].get(f, {})
            cards = [{"fields": {}, "view": v} for v in review.views(img, len(result["cards"]))]
            cards[card - 1]["fields"][f] = {"open": True, "value": old.get("value"),
                                            "choices": offers(f, old.get("value"), s["values"], list(old.get("readings", {}).values()), name)}
            self.rows[name] = {"id": name, "reel": reel, "frame": frame, "cards": cards, "correction": True}
            self.keep()
            self.api("/admin/suggestions", question | {"cards": cards, "image": picture(img)})
            done += 1
        return done


def add_images(api, folder: Path, rows: dict[str, dict], reel: str, books) -> int:
    """Put images of a reel that wait for a person on the page."""
    crops = {f["frame"]: f["crop"] for g in api(f"/admin/people/{reel}") for f in g["frames"]}
    todo = [n for n in sorted(crops) if f"{reel}-{n:05d}" not in rows][:PER_ROUND]
    if not todo:
        return 0
    film, results, _ = review.on_coordinator(api, reel, [], books, review.Arbiter(folder))
    pdf, count = pypdfium2.PdfDocument(HttpRangeFile(reel_url(reel))), 0
    for n in todo:
        name = f"{reel}-{n:05d}"
        cards = review.questions(name, results[n])
        row = {"id": name, "reel": reel, "frame": n, "cards": cards}
        if asked(row):
            img = imaging.crop(imaging.render(pdf, n, imaging.READ_DPI), crops[n])
            for card, view in zip(cards, review.views(img, len(cards))):
                card["view"] = view
                if "film" not in card and film.neighbours(n):
                    e = film.evidence(n)
                    card["film"] = [e["after"]["surname"], e["before"]["surname"]]
            api(f"/admin/review/{name}", {"cards": cards, "image": picture(img)})
            count += 1
        rows[name] = row
        gold.write_json(folder / "review.json", list(rows.values()))
    return count


def sync(api, folder: Path, test: Path | None, trusted: set[str] = frozenset(), books=None) -> int:
    """One round. Returns how much there was to do."""
    trusted = {t.lower() for t in trusted}
    (folder / "answers").mkdir(parents=True, exist_ok=True)
    index = folder / "review.json"
    if not index.exists():
        gold.write_json(index, [])
    rows = {r["id"]: r for r in json.loads(index.read_text())}
    # Test cards must stay unknown, so their reels never appear on the page.
    hidden = gold.reels_in(test) if test and (test / "sample.json").exists() else set()
    fixes, items = Corrections(api, folder, *((books.places, books.akten) if books else ())), api("/admin/review")
    # Decisions first: they do not need the archive, so they go on when it is down.
    done, credits = fixes.decide(items, trusted), {}
    for item in items:
        row = rows.get(item["id"])
        if not row:
            continue
        answer, credit = settle(row, item["answers"], trusted)
        if answer:
            gold.write_json(folder / "answers" / f"{item['id']}.json", answer)
            credits[item["id"]] = credit
        else:
            want = min(len({a["user"] for a in item["answers"]}) + 1, MOST)
            if want > item["need"]:
                api(f"/admin/review/{item['id']}/need", {"need": want})
    if credits:
        r = review.submit(api, folder, "", books)
        print(f"  review page: {r['settled']} images settled by people, {r['alone']} more by what they showed", flush=True)
        done += r["settled"] + r["alone"]
    reels = [r for r in api("/admin/waiting") if r not in hidden]
    waiting = {f"{reel}-{f['frame']:05d}" for reel in reels for g in api(f"/admin/people/{reel}") for f in g["frames"]}
    for name, row in rows.items():
        if name not in waiting and not row.get("closed"):  # settled, here or elsewhere
            if asked(row):
                api(f"/admin/review/{name}/close", {"credits": credits.get(name, [])})
            row["closed"] = True
            done += 1
    gold.write_json(index, list(rows.values()))
    done += fixes.ask(hidden)
    for reel in reels:
        if n := add_images(api, folder, rows, reel, books):
            print(f"  review page: {n} new images from {reel}", flush=True)
            done += n
    return done
