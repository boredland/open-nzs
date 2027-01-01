"""Checks what volunteers hand in. Runs on a trusted machine with the admin token.

The answers to the hidden test cards stay in the local gold folder; the coordinator
only knows which frames are tests.
"""

from __future__ import annotations

import json
import random
import time
from collections import Counter
from pathlib import Path

import pypdfium2

from . import gold, imaging, numbers, script
from .fields import CORE, FIELDS, NOTES, Reading, decide, normalise, one_person, parse_date
from .nara import HttpRangeFile, reel_url
from .order import Film
from .work import Api

# A group is finished when the CORE fields agree. Others are published with their own status.

# Deliberately low: tests catch junk and copied or invented answers, not honest
# mistakes. Weak models are outvoted later. Tune once real test results exist.
REJECT_BELOW = 0.25
BLOCK_BELOW, BLOCK_AFTER = 0.35, 40


def push_gold(api: Api, folder: Path) -> None:
    """Tell the coordinator which fully checked groups may be used as tests."""
    if gold.purpose(folder) != "test":
        raise SystemExit("that folder holds training cards")
    store = gold.Store(folder)
    cache = folder / "crops.json"
    boxes = json.loads(cache.read_text()) if cache.exists() else {}
    reels: dict[str, list[int]] = {}
    for r in store.rows:
        if store.label(r["id"]):
            reels.setdefault(r["reel"], []).append(r["frame"])
    groups = []
    for reel, frames in reels.items():
        have = boxes.setdefault(reel, {})
        if missing := [n for n in frames if len(have.get(str(n), [])) != 2]:
            pdf = pypdfium2.PdfDocument(HttpRangeFile(reel_url(reel)))
            for n in missing:
                f = imaging.analyse(imaging.render(pdf, n, imaging.DETECT_DPI))
                have[str(n)] = [f.crop, f.hand]
            gold.write_json(cache, boxes)
        # Ordinary groups are all typed or all handwritten, so tests must be as well.
        for hand in (False, True):
            same = [n for n in frames if have[str(n)][1] is not None and script.is_hand(have[str(n)][1]) == hand]
            if same:
                groups.append({"id": f"{reel}-{'hand' if hand else 'typed'}", "reel": reel, "hand": hand, "frames": [
                    {"frame": n, "crop": have[str(n)][0]} for n in random.sample(same, len(same))]})
    print(f"{api('/admin/gold', {'groups': groups})['groups']} test groups active")


def check_prep(reel: str, data: dict, sample: int = 8) -> str | None:
    """Redo a few random frames. Returns a reason to reject, or None."""
    pdf = pypdfium2.PdfDocument(HttpRangeFile(reel_url(reel)))
    if len(pdf) != data["pages"]:
        return f"{data['pages']} frames reported, the reel has {len(pdf)}"
    for n in random.sample(range(1, len(pdf) + 1), min(sample, len(pdf))):
        want = imaging.analyse(imaging.render(pdf, n, imaging.DETECT_DPI))
        kind, box, *hand = data["frames"][n - 1]
        if kind != want.kind or max(abs(a - b) for a, b in zip(box, want.crop)) > 0.02:
            return f"frame {n} does not match"
        if want.kind == "front" and abs(hand[0] - want.hand) > 0.15:
            return f"frame {n}: typed or handwritten does not match"
    return None


def check_read(work: list[dict], data: dict, store: gold.Store | None) -> dict:
    right = total = 0
    redo = []
    for item in work:
        rows = data["results"][item["id"]]
        if item["task"]:
            if any("error" in r for r in rows.values()):
                redo.append(item["task"])
            continue
        for frame, r in rows.items():
            label = store.label(f"{item['reel']}-{int(frame):05d}") if store else None
            if not label or "error" in r:
                continue
            if label["status"] == "no_card":
                total += 1
                right += not r["cards"]
                continue
            for truth, read in gold.pair_cards(label["cards"], r["cards"]):
                for f in CORE:
                    if truth.get(f) and "[unclear]" not in truth[f].lower():
                        total += 1
                        right += gold.same(f, truth, read)
    return {"redo": redo, "gold_right": right, "gold_total": total}


def compare(frames: list[int], readings: list[tuple[str, str, dict]], books=None,
            film: Film | None = None) -> dict:
    """Compare readings of one group: (user, family, {frame: {"cards": [...]}}).

    Returns {frame: {"agreed": bool, "cards": [...]}}. `books` and `film` may decide
    between surnames that were read: the field becomes "supported", never "agreed", and
    carries the evidence. Other address book matches are kept as hints for people.
    """
    result = {}
    for n in frames:
        # A later reader may have seen only some frames of the group.
        lists = [(u, fam, rows[str(n)]["cards"]) for u, fam, rows in readings if str(n) in rows]
        asked = [bool(rows[str(n)].get("notes")) for _, _, rows in readings if str(n) in rows]
        longest = max((cards for _, _, cards in lists), key=len)
        aligned = [[Reading(u, fam, c) for c in (x[1] for x in gold.pair_cards(longest, cards))] if longest else []
                   for u, fam, cards in lists]
        agreed, cards = True, []
        for k in range(len(longest)):
            card = {}
            for f in FIELDS:
                seen = [a[k] for a in aligned]
                status, value = decide(f, seen)
                if f == "nsdap_mitgl_nr" and status != "empty":
                    seen = without_old_number(seen)
                    status, value = decide(f, seen)
                    if status == "empty":  # readers contradict each other about which one is old
                        status = "disputed"
                if status != "empty":
                    card[f] = {"status": status, "value": value,
                               "readings": {a[k].contributor: a[k].card.get(f) for a in aligned}}
                    if status == "agreed" and one_person(f, seen):
                        card[f]["one_person"] = True
            for f in NOTES:  # only from readers who were asked; without an entry nobody knows
                seen = [a[k] for a, yes in zip(aligned, asked) if yes]
                status, value = decide(f, seen)
                if status != "empty" or len({r.family for r in seen}) > 1:
                    card[f] = {"status": status, "value": value, "readings": {r.contributor: r.card.get(f) for r in seen}}
                    if status == "agreed" and one_person(f, seen):
                        card[f]["one_person"] = True
            if "nachname" in card and (books or film):
                consult(card["nachname"], [a[k].card for a in aligned], n, books, film)
            if "nsdap_mitgl_nr" in card:
                check_number(card["nsdap_mitgl_nr"], [a[k].card for a in aligned])
            if books and books.places:
                books.places.settle(card)
            if any(card.get(f, {}).get("status", "empty") not in ("agreed", "supported", "empty") for f in CORE):
                agreed = False
            cards.append(card)
        result[n] = {"agreed": agreed, "cards": cards}
    return result


def consult(name: dict, readings: list[dict], frame: int, books, film: Film | None) -> None:
    """Weigh the surname of one card against address books and its place on the film.

    Either may decide between surnames that were read. If they contradict each other, neither
    does. An agreed surname in the wrong place becomes "misplaced" and gets another reader:
    two models often misread the same letter."""
    from_books, hits = None, []
    values = list({k: v for r in readings if (v := r.get("nachname")) and (k := normalise("nachname", v))}.values())
    choice = film.choose(frame, values) if film else None
    if name["status"] == "agreed":
        if not film or film.fits(frame, name["value"]) is not False:
            return
        name |= {"status": "misplaced", "film": film.evidence(frame)}
    elif name["status"] != "disputed":
        return
    if books:
        from .books import backed, shareable

        hits = books.find([r for r in readings if r])
        from_books = backed(values, hits)
    picked = {normalise("nachname", v) for v in (choice, from_books and from_books[0]) if v}
    if from_books and film and film.fits(frame, from_books[0]) is False:
        picked.clear()
    if len(picked) == 1:
        name |= {"status": "supported", "value": choice or from_books[0]}
        if from_books:
            name["evidence"] = shareable(from_books[1])
        if choice:
            name["film"] = film.evidence(frame)
    elif hits:
        name["hints"] = [shareable(h) for h in hits[:5]]


def without_old_number(readings: list[Reading]) -> list[Reading]:
    """Leave out readings that give a number which another reader saw as the struck-out old one.

    The new number counts. Two others who only saw the old one must not outvote it."""
    old = {normalise("nsdap_mitgl_nr_alt", r.card.get("nsdap_mitgl_nr_alt")) for r in readings
           if normalise("nsdap_mitgl_nr", r.card.get("nsdap_mitgl_nr"))} - {None}
    return [r for r in readings if normalise("nsdap_mitgl_nr", r.card.get("nsdap_mitgl_nr")) not in old]


def one_digit_apart(a: str, b: str) -> bool:
    """One leading digit differs, or the first is missing. All other digits were then read twice."""
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1 and abs(int(a) - int(b)) >= numbers.MARGIN
    return a[1:] == b or b[1:] == a


def check_number(number: dict, readings: list[dict]) -> None:
    """Weigh the member number of one card against its admission date.

    The only number that fits wins ("supported") if another reading is one digit away from it.
    Otherwise it may be a struck-out old number, or have a wrong digit the date cannot show.
    An agreed number that does not fit becomes "doubtful" and gets another reader, unless three
    already agree: some people kept an old number. If somebody saw two numbers on the card, the
    date says nothing: it may belong to either."""
    if any(r.get("nsdap_mitgl_nr_alt") for r in readings):
        return
    dates = Counter(d for r in readings if (d := parse_date(r.get("aufn_eingetr") or "")))
    top = dates.most_common(2)
    if not top or top[0][1] < 2 or (len(top) > 1 and top[1][1] == top[0][1]):
        return  # the date itself is uncertain
    joined = top[0][0]
    votes = Counter(n for r in readings if (n := normalise("nsdap_mitgl_nr", r.get("nsdap_mitgl_nr"))))
    verdict = {n: numbers.fits(n, joined) for n in votes}
    if None in verdict.values() or number["status"] not in ("agreed", "disputed"):
        return
    if number["status"] == "agreed":
        n = normalise("nsdap_mitgl_nr", number["value"])
        if verdict[n] or votes[n] >= 3:
            return
        number["status"] = "doubtful"
    good = [n for n, ok in verdict.items() if ok]
    if len(good) == 1 and any(one_digit_apart(good[0], n) for n in votes):
        value = next(r["nsdap_mitgl_nr"] for r in readings if normalise("nsdap_mitgl_nr", r.get("nsdap_mitgl_nr")) == good[0])
        number |= {"status": "supported", "value": value.strip(), "joined": "-".join(f"{p:02d}" for p in joined if p)}


def surnames(frames: dict) -> list[tuple[int, str]]:
    """The settled surnames in a comparison, as neighbours for other cards."""
    return [(n, name["value"]) for n, f in frames.items() for c in f["cards"]
            if (name := c.get("nachname", {})).get("status") in ("agreed", "supported")]


def run_once(api: Api, folder: Path | None, books=None) -> int:
    store = gold.Store(folder) if folder and (folder / "sample.json").exists() else None
    done = 0
    for p in api("/admin/pending"):
        data = api(f"/admin/submission/{p['id']}")["data"]
        if p["kind"] == "prep":
            reason = check_prep(p["work"][0]["reel"], data)
            verdict = {"accept": reason is None, "reason": reason}
        else:
            verdict = check_read(p["work"], data, store)
            right, total = verdict["gold_right"], verdict["gold_total"]
            all_right, all_total = p["past_right"] + right, p["past_total"] + total
            ok = not total or right / total >= REJECT_BELOW
            verdict |= {"accept": ok, "reason": None if ok else "too many errors on test cards"}
            if all_total >= BLOCK_AFTER and all_right / all_total < BLOCK_BELOW:
                api(f"/admin/block/{p['user_id']}", {})
                print(f"  blocked {p['handle']}: {all_right} of {all_total} test fields right")
                done += 1
                continue
        api(f"/admin/verdict/{p['id']}", verdict)
        tests = f", tests {verdict['gold_right']}/{verdict['gold_total']}" if p["kind"] == "read" else ""
        print(f"  {p['kind']} by {p['handle']}: {'accepted' if verdict['accept'] else 'rejected, ' + verdict['reason']}{tests}")
        done += 1

    cache: dict = {}
    groups, known, finished = [], {}, {}
    for t in api("/admin/ready"):
        numbers, readings = fetch(api, t, cache)
        finished[t["reel"]] = bool(t["final"])
        groups.append((t, numbers, readings))
        # Cards that are judged together are neighbours of each other as well.
        if t["reel"] not in known:
            known[t["reel"]] = [tuple(x) for x in api(f"/admin/names/{t['reel']}")]
        known[t["reel"]] += surnames(compare(numbers, readings))
    films = {reel: Film(names, finished[reel]) for reel, names in known.items()}
    for t, numbers, readings in groups:
        frames = compare(numbers, readings, books, films[t["reel"]])
        status = [c["nachname"]["status"] for f in frames.values() for c in f["cards"] if "nachname" in c]
        notes = [f"{status.count(s)} surnames {text}" for s, text in (
            ("supported", "settled by film order or address books"), ("misplaced", "agreed but in the wrong place"))
            if s in status]
        closed = {n: f for n, f in frames.items() if f["agreed"]}
        answer = api(f"/admin/settle/{t['id']}", {
            "open": [n for n in frames if n not in closed], "names": surnames(closed),
            "result": {"reel": t["reel"], "frames": frames}})["status"]
        print(f"  group in {t['reel']}: {len(closed)} of {len(frames)} frames agreed"
              f"{''.join(', ' + x for x in notes)} -> {answer}")
        done += 1
    for r in api("/admin/finished"):
        final_check(api, r, books, cache)
        done += 1
    return done


def fetch(api: Api, group: dict, cache: dict) -> tuple[list[int], list[tuple[str, str, dict]]]:
    """Frame numbers of a group and everybody's readings of it."""
    readings = []
    for ref in group["leases"]:
        if ref["lease"] not in cache:
            cache[ref["lease"]] = api(f"/admin/submission/{ref['lease']}")
        s = cache[ref["lease"]]
        item = next(w for w in s["work"] if w["task"] == group["id"])
        again = ref.get("owner") and sum(r["user"] == ref["user"] for r in group["leases"]) > 1
        readings.append((f"{ref['user']}+{ref['family']}" if again else ref["user"], ref["family"], s["data"]["results"][item["id"]]))
    return [f["frame"] for f in group["frames"]], readings


def final_check(api: Api, r: dict, books, cache: dict) -> None:
    """Once per reel, when everything in it is read: check all surnames against close neighbours.

    Closes frames that were waiting for a person if the order now decides them, and sends
    settled surnames in the wrong place to another reader."""
    names = [tuple(x) for x in api(f"/admin/names/{r['reel']}")]
    waiting = [(t, *fetch(api, t, cache)) for t in r["groups"]]
    film = Film(names + [x for _, numbers, readings in waiting for x in surnames(compare(numbers, readings))], True)
    closed = 0
    for t, numbers, readings in waiting:
        frames = compare(numbers, readings, books, film)
        good = {n: f for n, f in frames.items() if f["agreed"]}
        if good:
            api(f"/admin/settle/{t['id']}", {"open": [n for n in frames if n not in good], "names": surnames(good),
                                             "final": True, "result": {"reel": r["reel"], "frames": good}})
            closed += len(good)
    wrong = sorted({n for n, name in names if film.fits(n, name) is False})
    api(f"/admin/finish/{r['reel']}", {"reopen": wrong})
    print(f"  final check of {r['reel']}: {closed} waiting frames settled, {len(wrong)} sent to another reader")


def loop(api: Api, folder: Path | None, once: bool, books=None, page=None) -> None:
    """`page` does one round of the public review page."""
    while True:
        n = run_once(api, folder, books)
        n += page() if page else 0
        if once:
            return
        if not n:
            time.sleep(30)
