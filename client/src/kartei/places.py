"""Lists of German places from 1938/39, as evidence for places on the cards (docs/grounding.md).

`build` takes the names out of the recognised text of two books. `Places` then chooses between
readings that look alike, if only one of them is a place. It never supplies a value.
"""

from __future__ import annotations

import re
from pathlib import Path

from rapidfuzz import fuzz

from . import gaue
from .books import plain
from .fields import normalise

FIELDS = ("geb_ort", "wohnort", "ortsgr")
ALIKE = 65  # of 100; readings further apart are often different entries, not misread letters

SHORT = r"(?:L[a-z]?[mn]|St|Stgm|Bd|Hgr|Anf|Hf|Kr|Bz|Amtsh|Gm|Epg|Eg|Sta|Ag|Fi|Ba|Ofl|Klb|Vw|Rg)"
WORD = rf"(?!{SHORT}\b)[A-ZÄÖÜ][a-zäöüß]+"
NUMBER = re.compile(r"\d+|\b[ivx]+\b")
NAME = rf"{WORD}(?:[- ]{WORD})*"
# "Badersleben Kr Oschersleben Lgm 1679 P Epg Sta - Kr Fi Oschersleben": what ends a name in the Ortsbuch
KIND = rf"(?:{SHORT}|über|bei|heißt|am|an|im|in|ob|und|[A-ZÄÖÜ]|[sf|]|\d+)"
# "Palling Oberbayern" is also Palling, but "Klein Möringen" is not Klein.
PART = re.compile(r"(?:bad|gro(?:ss|ß)|klein|neu|alt|ober|unter|nieder|hohen|sankt|deutsch|polnisch|wendisch|schloss|hinter|vorder|mittel|kloster|markt)", re.I)
ENTRY = re.compile(rf"({NAME}?)\s+{KIND}(?=[\s.*=–-]|$)")
NAMED = re.compile(rf"\b(?:über|bei|Gm|Kr|Ag|Bz)\s+({NAME}?)(?=\s*(?:[-–=]|$|{KIND}\b))")


def clean(s: str) -> str:
    s = re.sub(r"\s+", " ", plain(re.sub(r"[^\w ]", " ", s))).strip()
    return re.sub(r"^(land|stadt)?kreise? ", "", s)


def from_ortsbuch(text: str) -> set[str]:
    """Names in Müllers Großes Deutsches Ortsbuch: the entries, and the places they mention."""
    out = set()
    # What text recognition makes of the round s and ck of Fraktur: "Günters5berge", "Lübe>".
    text = re.sub(r"(?<=[a-zäöü])s?[358S](?=[a-z])", "s", text.replace("ſ", "s"))
    text = re.sub(r"c?>", "ck", text)
    for line in text.splitlines():
        line = line.strip()
        if m := ENTRY.match(line):
            out.add(m[1])
        out.update(NAMED.findall(line))
    out |= {first for n in out if " " in n and not PART.fullmatch(first := n.split()[0])}
    # "Egelöbach": the round s again. Which ö are real is unknown, so both spellings go in.
    return out | {re.sub(r"(?<=[lnr])ö(?=[bdfghkrtw])", "s", n) for n in out}


def from_register(text: str) -> set[str]:
    """Names in the Amtliches Gemeindeverzeichnis: "Buckow//Wendisch ..... 4/29" is Wendisch Buckow.

    "—" repeats the name above, unless columns were read across."""
    out, last = set(), None
    for line in text.splitlines():
        cells = re.split(r"[|\]\\}]", line)
        for cell in cells:
            m = re.match(rf"\s*(—|{NAME})\s*(?:[/|\[]{{2}}\s*([A-ZÄÖÜ][a-zäöüß]+)(-?))?(?=,|\s*\.|\s*\d+/\d+|\s+[a-z]{{1,2}}\.|\s*$)", cell)
            if not m or m[1] == "—" and len(cells) > 1:
                continue
            if m[1] != "—":
                last = m[1]
                out.add(last)
            if m[2] and last:
                out.add(f"{m[2]}{last.lower()}" if m[3] else f"{m[2]} {last}")
    return out


def build(ortsbuch: Path, register: Path, out: Path) -> dict[str, int]:
    """Both folders hold one text file a page. Writes one name a line."""
    count, names = {}, set()
    for title, folder, take in (("ortsbuch", ortsbuch, from_ortsbuch), ("register", register, from_register)):
        found = set()
        for page in sorted(folder.glob("*.txt")):
            found |= {c for n in take(page.read_text()) if len(c := clean(n)) > 2}
        if not found:
            raise SystemExit(f"no place names in {folder}")
        count[title] = len(found)
        names |= found
    out.write_text("\n".join(sorted(names)) + "\n")
    return count | {"places": len(names)}


class Places:
    def __init__(self, path: Path):
        self.names = set(path.read_text().split("\n")) - {""}

    def known(self, value: str) -> bool:
        name = clean(value)
        short = re.sub(r" (am|an|im|in|ob|und|a|i|b|o)( .*)?$", "", name)
        return name in self.names or len(short) > 3 and short in self.names

    def choose(self, field: str, readings: list[str | None]) -> str | None:
        """The only reading that is a place, if all others look like it."""
        values = list({k: v.strip() for v in readings if v and (k := normalise(field, v))}.values())
        good = [v for v in values if self.known(v)]
        if len(values) < 2 or len(good) != 1:
            return None
        return good[0] if all(v == good[0] or alike(v, good[0]) for v in values) else None

    def settle(self, card: dict) -> None:
        """Decide disputed places and the Gau of a compared card: they become "supported"."""
        gaue.settle(card)
        for f in FIELDS:
            c = card.get(f)
            if c and c["status"] == "disputed" and (value := self.choose(f, list(c["readings"].values()))):
                c |= {"status": "supported", "value": value, "evidence": {"kind": "place"}}


def alike(a: str, b: str) -> bool:
    a, b = clean(a), clean(b)
    # "Wien 11", "Wien II" and "Wr. Neustadt" say more than "Wien" and "Neustadt": not a misread letter.
    if len(a.split()) != len(b.split()) or NUMBER.findall(a) != NUMBER.findall(b):
        return False
    return min(len(a), len(b)) > 3 and abs(len(a) - len(b)) < 4 and fuzz.ratio(a, b) >= ALIKE
