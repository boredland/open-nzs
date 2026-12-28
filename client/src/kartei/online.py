"""Questions for volunteers on the public review page.

The judge runs `sync` now and then. It puts images that wait for a person on the page, collects
the answers and hands the settled ones to the coordinator. The folder holds what was asked and
decided, in the same form as for `kartei review`:

  review.json, answers/   as in review.py; each answer file names the people behind it ("by")
  arbiter.jsonl           optional, readings of a stronger model

An answer counts once two people gave the same one. People named in `trusted` decide alone.
"""

from __future__ import annotations

import base64
import json
import time
from collections import Counter
from pathlib import Path

import pypdfium2

from . import gold, imaging, review
from .fields import CORE, normalise
from .nara import HttpRangeFile, reel_url

PER_ROUND = 40  # new images each time, so that checking other work does not wait long
MOST = 5  # people asked about one image before it is left to a trusted person


def asked(row: dict) -> list[tuple[int, str]]:
    return [(i, f) for i, c in enumerate(row["cards"]) for f in CORE if c["fields"].get(f, {}).get("open")]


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
            best = winner({u: same(f, a["value"]) for u, a in votes.items()})
            if best is None:
                return None, []
            agree = [a for a in votes.values() if same(f, a["value"]) == best]
            q = row["cards"][i]["fields"][f]
            fields[f"{i}.{f}"] = {
                "value": Counter(a["value"] for a in agree).most_common(1)[0][0], "shown": q["choices"], "was": q["value"],
                "saved": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(max(a["at"] for a in agree) / 1000))}
            right.append({a["user"] for a in agree})
    credit = sorted(set.intersection(*right)) if right else []
    names = sorted({a["handle"] for a in given if any(a["user"] in r for r in right)}, key=str.lower)
    return {"fields": fields, "no_card": no_card, "by": " + ".join(names)}, credit


def add_images(api, folder: Path, rows: dict[str, dict], reel: str, books) -> int:
    """Put images of a reel that wait for a person on the page."""
    import cv2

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
            ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
            assert ok
            api(f"/admin/review/{name}", {"cards": cards, "image": base64.b64encode(jpg.tobytes()).decode()})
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
    done, credits = 0, {}
    for item in api("/admin/review"):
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
    for reel in reels:
        if n := add_images(api, folder, rows, reel, books):
            print(f"  review page: {n} new images from {reel}", flush=True)
            done += n
    return done
