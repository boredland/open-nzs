"""Denazification files of the people on the cards, from the archives' finding aids (docs/denazification.md).

`tools/fetch_denazification.py` fetches the entries, `build` makes one SQLite file of them and
`Files` finds those of a card. A link only says "probably the same person"; it changes no value.
"""

from __future__ import annotations

import gzip
import json
import re
import sqlite3
from pathlib import Path

from rapidfuzz import fuzz

from .books import key, plain
from .fields import parse_date

SETTLED = ("agreed", "supported", "arbitrated", "checked")
MOST = 5  # files shown for one card


def person(archive: str, label: str, view: list[str]) -> tuple[str, str, str] | None:
    """(surname, first name, birth date) of an entry; None if it is not about one person."""
    if archive == "nrw":  # "Entnazifizierung Karl Beispiel , geb. 23.09.1904 (Prokurist)"
        m = re.match(r"Entnazifizierung\s+(.+?)\s*,\s*geb\.\s*(\d\d?\.\d\d?\.\d{4})", label)
        if not m or " " not in m[1]:
            return None
        first, last = m[1].rsplit(" ", 1)
        born = m[2]
    else:  # "Beispiel, Karl" and a line "Geburtsdatum: 24.10.1899"
        m = re.search(r"Geburtsdatum: (\d\d?\.\d\d?\.\d{4})", "\n".join(view))
        if not m or "," not in label:
            return None
        last, first = (x.strip() for x in label.split(",", 1))
        born = m[1]
    date = parse_date(born, birth=True)
    return (last, first, "-".join(f"{x:02d}" for x in date)) if date and key(last) and first else None


def build(entries: Path, out: Path) -> dict[str, int]:
    """`entries` holds a folder per archive (nrw, bw) with the fetched pieces."""
    tmp = out.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.execute("CREATE TABLE files (born TEXT, surname TEXT, first TEXT, id TEXT PRIMARY KEY, archive TEXT, scan INTEGER) WITHOUT ROWID")
    count = {}
    for archive in ("nrw", "bw"):
        if not json.loads((entries / archive / "cursor.json").read_text())["done"]:
            raise SystemExit(f"{archive} is not fetched completely")
        seen = people = 0
        for piece in sorted((entries / archive).glob("*.json.gz")):
            rows = []
            for d in json.loads(gzip.decompress(piece.read_bytes())):
                seen += 1
                if (p := person(archive, d["label"][0], d.get("view", []))) and re.fullmatch(r"[0-9A-Z]{32}", d["id"]):
                    rows.append((p[2], p[0], p[1], d["id"], archive, d.get("digitalisat") == "true"))
            db.executemany("INSERT OR IGNORE INTO files VALUES (?,?,?,?,?,?)", rows)
            people += len(rows)
        count |= {f"{archive} entries": seen, f"{archive} people": people}
    db.execute("CREATE INDEX by_born ON files (born)")
    db.commit()
    db.close()
    tmp.replace(out)
    return count


def same_first(a: str, b: str) -> bool:
    """One first name in common; spelling may differ a little (Carl, Karl)."""
    return any(x == y or min(len(x), len(y)) > 2 and fuzz.ratio(x, y) >= 75
               for x in plain(re.sub(r"[-.]", " ", a)).split() for y in plain(re.sub(r"[-.]", " ", b)).split() if len(x) > 1 and len(y) > 1)


def same_surname(a: str, b: str) -> bool:
    a, b = key(a), key(b)
    return a == b or min(len(a), len(b)) > 4 and fuzz.ratio(a, b) >= 85


class Files:
    def __init__(self, path: Path):
        self.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)

    def find(self, fields: dict) -> list[dict]:
        """Files of the person on a card: full birth date, surname and a first name must be settled and fit."""
        def settled(f: str) -> str:
            c = fields.get(f) or {}
            return (c.get("value") or "") if c.get("status") in SETTLED else ""

        date = parse_date(settled("geb_datum"), birth=True) if settled("geb_datum") else None
        if not date or None in date:
            return []
        rows = self.db.execute("SELECT surname, first, id, archive, scan FROM files WHERE born = ? ORDER BY scan DESC, id",
                               ("-".join(f"{x:02d}" for x in date),))
        return [{"id": i, "archive": archive, "scan": bool(scan)} for last, first, i, archive, scan in rows
                if same_surname(last, settled("nachname")) and same_first(first, settled("vorname"))][:MOST]
