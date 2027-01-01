"""Denazification and some other files of the people on the cards, from the archives' finding aids (docs/denazification.md).

`tools/fetch_denazification.py` fetches the entries of the Deutsche Digitale Bibliothek, lists.py knows others; `build` makes one SQLite file of them and
`Files` finds those of a card. A link only says "probably the same person"; it changes no value.
"""

from __future__ import annotations

import gzip
import json
import re
import sqlite3
from pathlib import Path

from rapidfuzz import fuzz

from . import lists
from .books import key, plain
from .fields import parse_date

SETTLED = ("agreed", "agreed_one_person", "supported", "arbitrated", "checked")
MOST = 5  # files shown for one card
# North Rhine-Westphalia, Baden-Württemberg, Schleswig-Holstein, Brandenburg, Berlin, and the files of the
# Reichskulturkammer in the Bundesarchiv, which are no denazification files and are never called so.
ARCHIVES = ("nrw", "bw", "sh", "bb", "be", "rkk")


DATE = r"\d{1,2}\.\s?\d{1,2}\.\s?\d{4}"
WORD = r"[^\W\d_][\w'’.-]*"


def people(archive: str, label: str, view: list[str]) -> list[tuple[str, str, str]]:
    """(surname, first name, birth date) of everybody an entry names. Some entries list a whole box of files."""
    text = "\n".join([label, *view])
    if archive == "nrw":  # "Entnazifizierung Karl Beispiel , geb. 23.09.1904 (Prokurist)"
        found = [(m[2], m[1], m[3]) for m in re.finditer(rf"^Entnazifizierung\s+(.+)\s(\S+?)\s*,\s*geb\.\s*({DATE})", label)]
    elif archive == "bw":  # "Beispiel, Karl" and a line "Geburtsdatum: 24.10.1899"
        m = re.search(rf"Geburtsdatum: ({DATE})", text)
        found = [(*label.split(",", 1), m[1])] if m and "," in label else []
    elif archive == "sh":  # "Angaben zur Person (2): Personenname: Beispiel, Karl", then the same with "Geburtsdatum"
        who = re.findall(r"Angaben zur Person( \(\d+\))?: (Personenname|Geburtsdatum): ([^\n]+)", text)
        born = {n: v for n, what, v in who if what == "Geburtsdatum"}
        found = [(*v.split(",", 1), born[n]) for n, what, v in who if what == "Personenname" and "," in v and n in born]
        # "Fragebögen von: Beispiel, Karl (geb. 03.01.1885) Muster, Anna (geb. ...)"
        found += re.findall(rf"(?<!\w)({WORD}(?: {WORD})?), ({WORD}(?: {WORD}){{0,4}}) \(geb\.?\s*({DATE})\)", text)
        m = re.search(rf"^Enthält: geb\. ({DATE})", text, re.M)  # the label is the name
        found += [(*label.split(",", 1), m[1])] if m and "," in label else []
    elif archive == "bb":  # "Beispiel (Beyspiel), Karl, *13.07.1911. - Muster geb. Probe, Anna, *..."
        if "außerhalb Entnazifizierung" in text or "Entnazifizierung" not in text and "Kontrollratsdirektive" not in text and "SMAD-Befehl" not in text:
            return []
        found = re.findall(rf"(?<!\w)({WORD}(?: {WORD}){{0,3}})(?: \([^)]*\))?, ({WORD}(?: {WORD}){{0,4}}), \*\s?({DATE})", text)
    elif archive == "be":  # "Entnazifizierungsverfahren Anna Muster geb. Probe (*17.01.1910)", "Vorgang Nr. 4451 Karl Beispiel (*...).- Nr. 4452 ..."
        found = [(m[2], m[1], m[3]) for m in re.finditer(
            rf"(?:verfahren|\bzu|\bund|\bNr\. [\dIVX/]+) ((?:{WORD} ){{1,5}}?)((?:(?:von|van|de|der) )*{WORD})(?: geb\. [^(]+)? \(\*({DATE})", text)]
    else:  # rkk: "Beispiel, Karl Geburtsdatum: 19.9.1906"
        found = re.findall(rf"^([^,\n]+), ([^\n]+?) Geburtsdatum: ({DATE})", text, re.M)
    return tidy(found)


def tidy(found: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """Each person once, with the birth date as year-month-day; those without a usable name or whole date are left out."""
    out = {}
    for last, first, born in found:
        last = re.sub(r"\s*(?:\(.*|\bgeb\..*|\bverw\..*)", "", last).strip(" -.")
        date = parse_date(re.sub(r"\s", "", born), birth=True)
        if date and None not in date and key(last) and first.strip():
            out.setdefault((key(last), first.strip(), date), (last, first.strip(), "-".join(f"{x:02d}" for x in date)))
    return list(out.values())


def build(entries: Path, out: Path) -> dict[str, int]:
    """`entries` holds a folder per archive with the fetched pieces, and more lists in `lists` (lists.py).

    A list that is still being fetched is left out, so it holds up nothing."""
    tmp = out.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.execute("CREATE TABLE files (born TEXT, surname TEXT, first TEXT, id TEXT, archive TEXT, scan INTEGER, people INTEGER, ref TEXT, url TEXT)")
    count = {}
    for archive in ARCHIVES:
        if not json.loads((entries / archive / "cursor.json").read_text())["done"]:
            raise SystemExit(f"{archive} is not fetched completely")
        seen = named = 0
        for piece in sorted((entries / archive).glob("*.json.gz")):
            rows = []
            for d in json.loads(gzip.decompress(piece.read_bytes())):
                seen += 1
                if re.fullmatch(r"[0-9A-Z]{32}", d["id"]):
                    who = people(archive, d["label"][0], d.get("view", []))
                    rows += [(born, last, first, d["id"], archive, d.get("digitalisat") == "true", len(who), None, None) for last, first, born in who]
            db.executemany("INSERT INTO files VALUES (?,?,?,?,?,?,?,?,?)", rows)
            named += len(rows)
        count |= {f"{archive} entries": seen, f"{archive} people": named}
    for folder in sorted(p.parent for p in (entries / "lists").glob("*/source.json")):
        if not lists.complete(folder):
            count[f"{folder.name} (incomplete, left out)"] = 0
            continue
        seen = named = 0
        for found, ref, url, archive in lists.read(folder):
            seen += 1
            who = tidy(found)
            db.executemany("INSERT INTO files VALUES (?,?,?,?,?,?,?,?,?)",
                           [(born, last, first, url or f"{archive}, {ref}", archive, False, len(who), ref, url) for last, first, born in who])
            named += len(who)
        count |= {f"{folder.name} entries": seen, f"{folder.name} people": named}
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
        # an index made before lists.py has no signatures and addresses
        self.more = "ref, url" if any(c[1] == "ref" for c in self.db.execute("PRAGMA table_info(files)")) else "NULL, NULL"

    def find(self, fields: dict) -> list[dict]:
        """Files of the person on a card: full birth date, surname and a first name must be settled and fit."""
        def settled(f: str) -> str:
            c = fields.get(f) or {}
            return (c.get("value") or "") if c.get("status") in SETTLED else ""

        date = parse_date(settled("geb_datum"), birth=True) if settled("geb_datum") else None
        if not date or None in date:
            return []
        rows = self.db.execute(f"SELECT surname, first, id, archive, scan, people, {self.more} FROM files WHERE born = ? ORDER BY archive = 'rkk', scan DESC, id",
                               ("-".join(f"{x:02d}" for x in date),))
        # files of the Deutsche Digitale Bibliothek have an id there, others a signature and mostly an address
        found = {i: ({"ref": ref} | ({"url": url} if url else {}) if ref else {"id": i}) | {"archive": archive, "scan": bool(scan), "several": people > 1}
                 for last, first, i, archive, scan, people, ref, url in rows
                 if same_surname(last, settled("nachname")) and same_first(first, settled("vorname"))}
        return list(found.values())[:MOST]
