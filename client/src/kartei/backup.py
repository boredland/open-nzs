"""Backup of the live coordinator, and the public download made from it.

  <folder>/state/<date>.json.gz   its tables, one file a day
  <folder>/files/...              everything it stored; files never change, so only new ones are fetched

The download holds finished images of reels that had their final check. Reels with test cards are left out.
"""

from __future__ import annotations

import base64
import csv
import gzip
import io
import itertools
import json
import os
import re
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import gold
from .fields import FIELDS, NOTES, flags, parse_date, person
from .nara import reel_url, tiff_url
from .review import SETTLED

ITEM = "https://www.deutsche-digitale-bibliothek.de/item/"  # page of a denazification file
KEEP_DAYS = 30  # after that, the first copy of each month stays
SURE = (*SETTLED, "agreed_one_person", "checked")


def raw(api, path: str, data: bytes | None = None) -> bytes:
    req = urllib.request.Request(api.server + path, data, {
        "User-Agent": "kartei/0.1.0", "Authorization": f"Bearer {api.token}", "Content-Type": "application/octet-stream"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()


def again(work, *args, tries: int = 5):
    for i in range(tries):
        try:
            return work(*args)
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(2**i)


def write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def save(api, folder: Path, today: str | None = None) -> dict[str, int]:
    today = today or time.strftime("%Y-%m-%d")
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    # Tables first: every file they mention is then already there to be fetched.
    tables = {}
    for name in again(api, "/admin/tables"):
        rows = tables[name] = []
        while part := again(api, f"/admin/table/{name}?offset={len(rows)}"):
            rows += part
    files, cursor = [], ""
    while cursor is not None:
        page = again(api, f"/admin/files?cursor={urllib.parse.quote(cursor)}")
        files, cursor = files + page["files"], page["cursor"]
    root = (folder / "files").resolve()

    def fetch(item) -> int:
        key, size = item
        path = (root / key).resolve()
        if not path.is_relative_to(root):
            raise ValueError(f"bad file name: {key!r}")
        if path.exists() and path.stat().st_size == size:
            return 0
        data = again(raw, api, f"/admin/file?key={urllib.parse.quote(key)}")
        if len(data) != size:
            raise OSError(f"{key}: {len(data)} of {size} bytes")
        write(path, data)
        return 1

    with ThreadPoolExecutor(16) as pool:
        new = sum(pool.map(fetch, [f for f in files if not f[0].startswith("public/")]))
    missing = [r["r2_key"] for r in tables["leases"] if r["r2_key"] and not (root / r["r2_key"]).exists()]
    if missing:
        raise SystemExit(f"backup incomplete: {len(missing)} files missing, e.g. {missing[0]}")
    write(folder / "state" / f"{today}.json.gz", gzip.compress(json.dumps(tables).encode()))
    thin(folder / "state")
    return {"rows": sum(map(len, tables.values())), "files": len(files), "new": new}


def thin(folder: Path) -> None:
    days = sorted(p for p in folder.glob("*.json.gz") if re.fullmatch(r"\d{4}-\d\d-\d\d\.json\.gz", p.name))
    months = {p.name[:7]: p for p in reversed(days)}
    for p in days[:-KEEP_DAYS]:
        if months[p.name[:7]] != p:
            p.unlink()


def latest(folder: Path) -> Path:
    return max((folder / "state").glob("*.json.gz"))


def load(path: Path) -> dict[str, list[dict]]:
    return json.loads(gzip.decompress(path.read_bytes()))


def restore(api, folder: Path, state: Path | None = None) -> dict[str, int]:
    """Fill an empty coordinator from a backup."""
    tables = load(state or latest(folder))
    api("/admin/restore", {"step": "begin"})
    files = [p for p in (folder / "files").rglob("*") if p.is_file() and p.suffix != ".tmp"]

    def put(p: Path) -> None:
        again(api, "/admin/restore-file", {"key": str(p.relative_to(folder / "files")), "data": base64.b64encode(p.read_bytes()).decode()})

    with ThreadPoolExecutor(16) as pool:
        list(pool.map(put, files))
    for name, rows in tables.items():
        for i in range(0, len(rows), 1000):  # not repeated on errors: rows could go in twice
            api("/admin/restore", {"step": "rows", "table": name, "rows": [r for r in rows[i : i + 1000] if r.get("name") != "restoring"]})
    api("/admin/restore", {"step": "end"})
    return {"rows": sum(map(len, tables.values())), "files": len(files)}


# --- public download ------------------------------------------------------------


def age(name: str) -> tuple[int, int]:
    """Sort key of a result file: its round, then when a person or the final check changed it."""
    m = re.fullmatch(r"[0-9a-z]{15}-(\d+)(-(?:person|final))?(?:-(\d+))?\.json", name)
    if not m:
        raise ValueError(f"unknown result file: {name}")
    return int(m[1]), int(m[3] or bool(m[2]))


def told(c: dict) -> str:
    """The status as published: two models of one person are no independent readers."""
    return "agreed_one_person" if c["status"] == "agreed" and c.get("one_person") else c["status"]


def cards(folder: Path, hidden: set[str], places=None, akten=None):
    """Finished cards, one dict each, in film order. The list of `places` also decides cards that were finished before it existed."""
    tables = load(latest(folder))
    final = {r["reel"] for r in tables["finals"]} - hidden
    people = {u["id"]: u["handle"] for u in tables["users"]}
    models = {l["user_id"]: l["model"] for l in tables["leases"] if l["kind"] == "read"}
    lease = {l["id"]: l for l in tables["leases"] if "id" in l}
    claims = defaultdict(list)
    for c in tables.get("claims", ()):
        if c["state"] == "accepted" and c["lease_id"] in lease:
            claims[c["task_id"], c["user_id"]].append(lease[c["lease_id"]])

    def model(task: str, reader: str) -> str:
        """What somebody read this group with. Their first model, unless the reading names the family."""
        user, _, family = reader.partition("+")
        mine = [l for l in claims[task, user] if family in ("", l["family"])]
        return min(mine, key=lambda l: l["created_at"])["model"] if mine else models.get(user, "?")

    results = defaultdict(list)
    for p in (folder / "files" / "compared").glob("*.json"):
        results[p.name[:15]].append(p)
    out = []
    for t in tables["tasks"]:
        if t["kind"] != "read" or t["reel"] not in final:
            continue
        waiting = set() if t["status"] == "done" else {f["frame"] for f in json.loads(t["frames"])}
        frames: dict[int, dict] = {}
        for p in sorted(results[t["id"]], key=lambda p: age(p.name)):
            frames |= {int(n): f for n, f in json.loads(p.read_text())["frames"].items()}
        for f in json.loads(t["crops"]):
            n = f["frame"]
            if n in waiting:
                continue
            if not frames.get(n, {}).get("agreed"):
                raise SystemExit(f"{t['reel']} frame {n} is finished, but has no agreed result")
            for i, card in enumerate(frames[n]["cards"], 1):
                if places:
                    places.settle(card)
                out.append({"reel": t["reel"], "frame": n, "card": i, "fields": {
                    name: {"status": told(c), "value": c["value"] if c["status"] in SURE else None,
                           **({"by": c["by"]} if c["status"] in ("checked", "unreadable", "arbitrated") else {}),
                           "readings": [{"reader": people.get(person(u), "?"), "model": model(t["id"], u), "value": v} for u, v in c["readings"].items()]}
                    for name in FIELDS + NOTES if (c := card.get(name))}})
    for c in out if akten else ():
        c["files"] = akten.find(c["fields"])
    return sorted(out, key=lambda c: (c["reel"], c["frame"], c["card"]))


def cell(value: str | None) -> str:
    """Spreadsheets run text that starts like a formula, so that gets an apostrophe in front."""
    value = value or ""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def export(folder: Path, test: Path, places=None, akten=None) -> dict[str, bytes]:
    if not (test / "sample.json").exists():
        raise SystemExit(f"{test} holds no test cards, so it is unknown which reels must stay out")
    rows = cards(folder, gold.reels_in(test), places, akten)
    text = io.StringIO()
    w = csv.writer(text, lineterminator="\n")
    w.writerow(["reel", "frame", "card", *FIELDS, "geb_datum_iso", *(f"{f}_status" for f in FIELDS), "flags", "checked_by", "reel_pdf", "frame_tiff", "denazification_files", "reichskulturkammer_files", "denazification_files_offline", *NOTES, *(f"{f}_status" for f in NOTES)])
    for r in rows:
        values = {f: c["value"] for f, c in r["fields"].items()}
        r["flags"] = flags({f: v for f, v in values.items() if v})
        r["geb_datum_iso"] = iso(values.get("geb_datum"))
        by = sorted({c["by"] for c in r["fields"].values() if c["status"] in ("checked", "unreadable")})
        w.writerow([r["reel"], r["frame"], r["card"], *(cell(values.get(f)) for f in FIELDS), r["geb_datum_iso"] or "",
                    *(r["fields"].get(f, {}).get("status", "empty") for f in FIELDS), " ".join(f"{f}:{why}" for f, why in r["flags"].items()),
                    cell("; ".join(by)), reel_url(r["reel"]), tiff_url(r["reel"], r["frame"]),
                    *(" ".join(a.get("url") or ITEM + a["id"] for a in r.get("files", []) if (a["archive"] == "rkk") == rkk and ("id" in a or "url" in a)) for rkk in (False, True)),
                    cell("; ".join(f"{a['archive']}, {a['ref']}" for a in r.get("files", []) if "id" not in a and "url" not in a)),
                    *(cell(values.get(f)) for f in NOTES), *(r["fields"].get(f, {}).get("status", "unread") for f in NOTES)])
    info = {"made": time.strftime("%Y-%m-%d"), "cards": len(rows), "images": len({(r["reel"], r["frame"]) for r in rows}),
            "reels": len({r["reel"] for r in rows}), "licence": "CC0-1.0"}
    return {  # the byte order mark makes spreadsheets show umlauts correctly
        "cards.csv": b"\xef\xbb\xbf" + text.getvalue().encode(),
        "cards.jsonl.gz": gzip.compress("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode(), mtime=0),
        "info.json": json.dumps(info).encode()}


def iso(born: str | None) -> str | None:
    d = parse_date(born or "", birth=True)
    return "-".join(f"{x:02d}" for x in d if x) if d else None


def found(frame: int, card: int, fields: dict, files: list[dict] | None = None) -> dict:
    """A card as the viewer's search keeps it."""
    show = {f: [c["value"] if c["status"] in SURE else None, told(c)] for f in FIELDS + NOTES if (c := fields.get(f))}
    return {"frame": frame, "card": card, "born": iso(show.get("geb_datum", [None])[0]), "fields": show, "files": files or []}


def to_search(api, rows: list[dict], size: int = 200) -> None:
    """Bring the search of the viewer up to date. Each piece covers a stretch of a reel, so cards that vanished go as well."""
    for reel, group in itertools.groupby(rows, key=lambda r: r["reel"]):
        frames = [list(g) for _, g in itertools.groupby(group, key=lambda r: r["frame"])]
        pieces: list[list[dict]] = [[]]
        for cards_ in frames:  # an image is never split
            if len(pieces[-1]) + len(cards_) > size:
                pieces.append([])
            pieces[-1] += cards_
        for i, piece in enumerate(pieces):
            again(api, f"/admin/search/{reel}", {
                "from": 0 if i == 0 else piece[0]["frame"], "to": 99_999 if i == len(pieces) - 1 else pieces[i + 1][0]["frame"] - 1,
                "cards": [found(r["frame"], r["card"], r["fields"], r.get("files")) for r in piece]})


def newer_to_search(api, folder: Path, reels: set[str], places=None, akten=None) -> int:
    """Corrections decided after the backup: `to_search` has just put the old values back, so the new ones go in again."""
    count, cursor = 0, ""
    while cursor is not None:
        page = again(api, f"/admin/files?prefix=compared/&cursor={urllib.parse.quote(cursor)}")
        cursor = page["cursor"]
        new = [k for k, _ in page["files"] if "-person-" in k and not (folder / "files" / k).exists()]
        for key in sorted(new, key=lambda k: age(k.rsplit("/", 1)[1])):
            result = json.loads(again(raw, api, f"/admin/file?key={urllib.parse.quote(key)}"))
            for n, frame in result["frames"].items() if result["reel"] in reels else ():
                if frame.get("agreed"):
                    for card in frame["cards"] if places else ():
                        places.settle(card)
                    again(api, f"/admin/search/{result['reel']}", {"from": int(n), "to": int(n), "cards": [
                        found(int(n), i, c, akten and akten.find(c)) for i, c in enumerate(frame["cards"], 1)]})
                    count += 1
    return count


def publish(api, folder: Path, test: Path, places=None, akten=None) -> dict:
    made = export(folder, test, places, akten)
    rows = [json.loads(line) for line in gzip.decompress(made["cards.jsonl.gz"]).splitlines()]
    to_search(api, rows)
    newer_to_search(api, folder, {r["reel"] for r in rows}, places, akten)
    for name, data in made.items():  # info.json last
        write(folder / "public" / name, data)
        again(raw, api, f"/admin/publish/{name}", data)
    return json.loads(made["info.json"])
