"""Name lists of archives outside the Deutsche Digitale Bibliothek, for files.py.

Each list is a folder with a `source.json` ({"system": ..., "archive": name shown to readers}) and what
`tools/fetch_arcinsys.py` or `tools/fetch_apertus.py` stored in `list.sqlite`, or the finding aid of the Saarland as XML.
A new list of one of these systems needs no new code.
"""

from __future__ import annotations

import html
import json
import re
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from xml.etree import ElementTree

DAY = r"(?:\d{1,2}\.\s?(?:\d{1,2}\.|[A-Z][a-zä]+\.?)\s?\d{4}|\d{4}-\d\d-\d\d)"
# One server holds lists of several archives; the signature tells them apart.
BY_SIGNATURE = {"StAB": "Staatsarchiv Bremen", "NLA": "Niedersächsisches Landesarchiv", "HHStAW": "Hessisches Landesarchiv",
                "HStAD": "Hessisches Landesarchiv", "HStAM": "Hessisches Landesarchiv"}
Who = list[tuple[str, str, str]]  # surname, first name, birth date as written


def name(text: str) -> tuple[str, str] | None:
    last, comma, first = re.sub(r"\s*\([^)]*\)", "", text).partition(",")
    return (last.strip(), first.split(",")[0].strip()) if comma else None


def german(day: str) -> str:
    """1911-10-29 as 29.10.1911; other dates stay."""
    m = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)", day)
    return f"{m[3]}.{m[2]}.{m[1]}" if m else day


def person(text: str, day: str | None) -> Who:
    who = name(text)
    return [(*who, german(day))] if who and day and re.fullmatch(DAY, day) else []


def arcinsys(title: str, fields: dict, full: str | None) -> Who:
    """`full` is the text of the entry's own page, fetched where the list cuts the entry off."""
    if found := person(fields.get("Personenname", ""), fields.get("Geburtsdatum")):
        return found
    text = full or " ".join([title, fields.get("Enthält", "")])
    # "Name, Vorname, Titel: Beispiel, Karl Geburtsdatum: 15.09.1914"
    if m := re.search(rf"Name, Vorname, Titel: ([^:]{{1,120}}?) Geburtsdatum: ({DAY})", text):
        return person(m[1], m[2])
    # "Enthält: Beispiel, Karl, geb. 04.10.1891, Obersekretär; Muster, Anna, geb. ..."
    found = []
    for part in re.split(r";|\bEnth[aä]lt(?: u\.\s?a\.)?:|\b(?:Enth[aä]lt|Titel) (?=(?:Enth[aä]lt|Titel)\b)|(?<=\bEnthält) |(?<=\bTitel) ", text):
        if m := re.match(rf"\s*([^,:;]{{1,60}}), ([^,:;]{{1,60}})(?:, [^;]{{0,120}}?)?,? geb\. ({DAY})", part):
            found.append((m[1].strip(), m[2].strip(), german(m[3])))
    return found


def apertus(body: str) -> Who:
    """The table of people: a row of headings, then a row for each."""
    def cells(row: str) -> list[str]:
        return [html.unescape(re.sub(r"<[^>]+>", " ", c)).strip() for c in re.findall(r"<div class='newtd[^']*'>(.*?)</div>", row, re.S)]

    found: Who = []
    for table in re.split(r"<div class='table'\s*>", body)[1:]:
        heads, *rows = [cells(r) for r in re.split(r"<div class='tr'>", table)[1:]] or [[]]
        if "Betroffene(r)" in heads and "Geburtsdatum" in heads:
            who, born = heads.index("Betroffene(r)"), heads.index("Geburtsdatum")
            for r in rows:
                if len(r) > max(who, born):
                    found += person(r[who], r[born])
    return found


def saarland(title: str, people: list[str], born: str) -> Who:
    """The title says who was born when. `people` also holds maiden names, which the title spells otherwise."""
    starts = sorted((title.find(p), p) for p in set(people) if p in title)
    found = []
    for (at, p), end in zip(starts, [at for at, _ in starts[1:]] + [len(title)]):
        if m := re.search(rf"\bgeb(?:\.|oren) (?:am )?({DAY})", title[at:end]):
            found += person(p, m[1])
    return found or (person(people[0], born) if len(people) == 1 else [])


def database(folder: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{folder / 'list.sqlite'}?mode=ro", uri=True, timeout=60)


def complete(folder: Path) -> bool:
    system = json.loads((folder / "source.json").read_text())["system"]
    if system == "saarland":
        return True
    if not (folder / "list.sqlite").exists():
        return False
    db = database(folder)
    try:
        return db.execute("SELECT count(*) FROM state").fetchone()[0] > 0
    except sqlite3.OperationalError:  # no such table: the fetching has not come to its end
        return False
    finally:
        db.close()


def read(folder: Path) -> Iterator[tuple[Who, str, str | None, str]]:
    """(people, signature, address or None, archive) of every entry."""
    source = json.loads((folder / "source.json").read_text())
    if source["system"] == "saarland":
        for path in sorted(folder.glob("*.xml")):
            for _, o in ElementTree.iterparse(path):
                if o.tag == "Objekt":
                    def get(tag: str) -> str:
                        return o.findtext(tag) or ""

                    people = [p.strip() for p in get("Personen").split(";") if "," in p]
                    yield saarland(get("Titel"), people, get("Letztes_x032x_Geburtsdatum")), get("Signatur_x058x_"), None, source["archive"]
                    o.clear()
        return
    db = database(folder)
    if source["system"] == "arcinsys":
        for i, sig, title, fields, full in db.execute("SELECT id, sig, title, fields, text FROM rows LEFT JOIN details USING (id)"):
            archive = BY_SIGNATURE.get(re.split(r"[ ,]", sig)[0], source["archive"])
            yield arcinsys(title, json.loads(fields), full), sig, f"https://{source['host']}/arcinsys/detailAction?detailid={i}", archive
    elif source["system"] == "apertus":
        for i, sig, body in db.execute("SELECT id, sig, body FROM files"):
            yield apertus(body or ""), f"{source['holding']}, {sig}", f"https://apertus.rlp.de/index.php?PLINK=1&ID={i}", source["archive"]
    else:
        raise SystemExit(f"{folder}: unknown system {source['system']}")
    db.close()
