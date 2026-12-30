"""Lists of German places from 1938/39, as evidence for places on the cards (docs/grounding.md).

`build` takes the names out of the recognised text of two books. `Places` then chooses between
readings that look alike, if only one of them is a place. It never supplies a value.

`Groups` does the same for Ortsgruppen, by how often a name stands on the cards of a Gau. Its list comes
from a machine reading of all cards, with its errors, so being in it proves nothing: only being far more
common than the other reading does.

`Listed` holds the Ortsgruppen printed in party directories, so far those of the Austrian Gaue and the Sudetenland. Cards also name
groups that are not in it, so a missing name says nothing: only a similar reading that is in it does.

`build_wiki` takes the places in Europe out of German Wikipedia. With so many names, some misreading is always one of
them. So they are asked last, and only settle a field if no other reading is known to any list.
"""

from __future__ import annotations

import gzip
import re
from collections import Counter
from itertools import zip_longest
from pathlib import Path

from rapidfuzz import fuzz

from . import gaue
from .books import plain
from .fields import normalise

FIELDS = ("geb_ort", "wohnort", "ortsgr")
ALIKE = 65  # of 100; readings further apart are often different entries, not misread letters
CLOSE = 80  # the same for places from Wikipedia, at least; and they need this many letters
LETTERS = 5
COMMON = 10  # an Ortsgruppe must be seen this often, and this many times as often as the other readings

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


def column(folder: Path, name: str):
    """One column of a table that tools/rdata_columns.c wrote."""
    names = [n.strip() for n in re.search(r"names:(.*)", (folder / "meta").read_text())[1].split("|") if n.strip()]
    with (folder / f"{names.index(name) + 1:03d}.txt").open(encoding="utf-8", errors="replace") as f:
        for line in f:
            yield "" if line == "\\N\n" else line[:-1]


def build_groups(columns: Path, out: Path, without: str | None = None) -> dict[str, int]:
    """Count the Ortsgruppen of each Gau in the Kern & Vanberg dataset. `without` leaves out a reel, to measure on it."""
    raw = Counter()
    for folder in (columns / "ok", columns / "zk"):
        raw.update((o, g) for o, g, reel in zip_longest(*(column(folder, n) for n in ("ortsgr", "gau", "file_ID"))) if o and reel != without)
    count = Counter()
    for (group, area), n in raw.items():
        if name := clean(group):
            count[name, gaue.gau(area) or ""] += n
    count = {k: n for k, n in count.items() if n > 1}  # a single entry never matters
    if not count:
        raise SystemExit(f"no Ortsgruppen in {columns}")
    out.write_text("".join(f"{name}\t{area}\t{n}\n" for (name, area), n in sorted(count.items())))
    return {"names": len({name for name, _ in count}), "names with their Gau": len(count)}


EUROPE = set("AT BE CH CZ DE DK EE FR HR HU IT LT LU LV NL PL RO RS RU SI SK UA".split())
SQL = r"'((?:[^'\\]|\\.)*)'"


def rows(dump: Path):
    """The rows of a Wikipedia table: one stands on each line of the file."""
    with gzip.open(dump, "rt", encoding="utf-8", errors="replace") as f:
        yield from (line for line in f if line[0] == "(")


def build_wiki(folder: Path, out: Path) -> dict[str, int]:
    """Names of towns, municipalities and their parts, and redirects to them: those hold many former German names.

    The folder has dewiki-latest-{geo_tags,page,redirect}.sql.gz from dumps.wikimedia.org."""
    def table(name: str):
        return rows(folder / f"dewiki-latest-{name}.sql.gz")

    place = re.compile(rf"\(\d+,(\d+),{SQL},1,.*?,'(?:city|adm)[^']*',(?:NULL|{SQL}),'(\w\w)'")
    here = {m[1] for line in table("geo_tags") if (m := place.match(line)) and m[4] in EUROPE}
    page = re.compile(rf"\((\d+),0,{SQL},(\d)")
    titles, redirects = set(), {}
    for line in table("page"):
        if m := page.match(line):
            if m[3] == "1":
                redirects[m[1]] = m[2]
            elif m[1] in here:
                titles.add(m[2])
    to = re.compile(rf"\((\d+),0,{SQL}")
    also = {redirects[m[1]] for line in table("redirect") if (m := to.match(line)) and m[2] in titles and m[1] in redirects}
    names = set()
    for title in titles | also:
        title = title.replace("\\'", "'").replace("_", " ")
        if not re.search(r"[\d/:]", title):
            names.add(clean(re.sub(r" \(.*\)$", "", title).split(",")[0]))
    names = {n for n in names if len(n) > 2}
    if not names:
        raise SystemExit(f"no places in {folder}")
    out.write_text("\n".join(sorted(names)) + "\n")
    return {"places": len(names)}


class Groups:
    def __init__(self, path: Path):
        self.count = Counter()
        for line in path.read_text().splitlines():
            name, area, n = line.split("\t")
            self.count[name, area] = int(n)
            self.count[name] += int(n)

    def choose(self, readings: list[str | None], area: str | None) -> str | None:
        """The reading that is far more common in this Gau than all others, if they look like it. Without a Gau, in all of them."""
        def seen(v: str) -> int:
            return self.count[(clean(v), area) if area else clean(v)]

        values = sorted(different("ortsgr", readings), key=seen, reverse=True)
        if len(values) < 2 or seen(values[0]) < COMMON * max(1, seen(values[1])):
            return None
        return values[0] if all(alike(v, values[0]) for v in values[1:]) else None


class Listed:
    def __init__(self, path: Path):
        """One group a line: name, Kreis and Gau, with tabs between."""
        self.names: dict[str, set[str]] = {}
        for line in path.read_text().splitlines():
            group, kreis, area = line.split("\t")
            # Cards often name only the town, or leave out what tells it from others: "Graz", "Rohr" for "Rohr im Gebirge",
            # "Niemes" for "Niemes I".
            town = re.sub(r"-(Stadt|Land)$", "", kreis)
            whole = re.sub(r" [ivx]+( .*)?$", "", clean(group))
            for name in (clean(group), whole, clean(town), clean(area)):
                self.names.setdefault(area, set()).update(n for n in (name, without_suffix(name)) if len(n) > 3)

    def choose(self, readings: list[str | None], area: str | None) -> str | None:
        """The only reading that is a group of this Gau, if all others look like it."""
        values = different("ortsgr", readings)
        good = [v for v in values if clean(v) in self.names.get(area, ())]
        if len(values) < 2 or len(good) != 1:
            return None
        return good[0] if all(v == good[0] or alike(v, good[0]) for v in values) else None

    def doubts(self, field: dict, area: str | None) -> bool:
        """Two readers agree on a name that is not in the list, and another one read a similar name that is.

        If three agree, the value stays, as with member numbers."""
        value, readings = field["value"], [r for r in field["readings"].values() if r]
        if sum(normalise("ortsgr", r) == normalise("ortsgr", value) for r in readings) >= 3:
            return False
        return any((pick := self.choose([value, r], area)) and pick != value.strip() for r in readings)


def without_suffix(name: str) -> str:
    return re.sub(r" (am|an|im|in|ob|bei|und|a|i|b|o)( .*)?$", "", name)


def different(field: str, readings: list[str | None]) -> list[str]:
    return list({k: v.strip() for v in readings if v and (k := normalise(field, v))}.values())


class Places:
    def __init__(self, path: Path, groups: Path | None = None, listed: Path | None = None, wiki: Path | None = None):
        self.names = set(path.read_text().split("\n")) - {""}
        self.wiki = set(wiki.read_text().split("\n")) - {""} if wiki else set()
        self.groups = groups and Groups(groups)
        self.listed = listed and Listed(listed)

    def known(self, value: str, names: set[str] | None = None) -> bool:
        names = self.names if names is None else names
        name = clean(value)
        short = re.sub(r" (am|an|im|in|ob|und|a|i|b|o)( .*)?$", "", name)
        return name in names or len(short) > 3 and short in names

    def anywhere(self, value: str) -> bool:
        """Whether any list has this name, also as a common misreading."""
        name = clean(value)
        return bool(self.known(value) or self.known(value, self.wiki)
                    or self.groups and self.groups.count[name] >= COMMON
                    or self.listed and any(name in names for names in self.listed.names.values()))

    def last_resort(self, field: str, readings: list[str | None]) -> str | None:
        """The only reading that is a place in Wikipedia, if no other is known at all and they differ by a few letters."""
        values = different(field, readings)
        good = [v for v in values if self.known(v, self.wiki)]
        if len(values) < 2 or len(good) != 1 or len(clean(good[0])) < LETTERS:
            return None
        return good[0] if all(v == good[0] or not self.anywhere(v) and alike(v, good[0], CLOSE) for v in values) else None

    def choose(self, field: str, readings: list[str | None]) -> str | None:
        """The only reading that is a place, if all others look like it."""
        values = different(field, readings)
        good = [v for v in values if self.known(v)]
        if len(values) < 2 or len(good) != 1:
            return None
        return good[0] if all(v == good[0] or alike(v, good[0]) for v in values) else None

    def settle(self, card: dict) -> None:
        """Decide disputed places and the Gau of a compared card: they become "supported"."""
        gaue.settle(card)
        area = gaue.gau((card.get("gau") or {}).get("value") or "")
        group = card.get("ortsgr")
        if self.listed and group and group["status"] == "agreed" and self.listed.doubts(group, area):
            group["status"] = "doubtful"
        for f in FIELDS:
            c = card.get(f)
            if not c or c["status"] != "disputed":
                continue
            readings = list(c["readings"].values())
            picks = {"place": self.choose(f, readings)}
            if f == "ortsgr":
                picks["ortsgruppe"] = self.groups and self.groups.choose(readings, area)
                picks["listed"] = self.listed and self.listed.choose(readings, area)
                if picks["listed"]:
                    del picks["place"]  # that the other reading is a place somewhere says less than a group of this Gau
            picks = {kind: v for kind, v in picks.items() if v} or {"wikipedia": self.last_resort(f, readings)}
            if len({clean(v) for v in picks.values() if v}) == 1:  # otherwise the lists contradict each other
                kind, value = next(iter(picks.items()))
                c |= {"status": "supported", "value": value, "evidence": {"kind": kind}}


def alike(a: str, b: str, least: int = ALIKE) -> bool:
    a, b = clean(a), clean(b)
    # "Wien 11", "Wien II" and "Wr. Neustadt" say more than "Wien" and "Neustadt": not a misread letter.
    if len(a.split()) != len(b.split()) or NUMBER.findall(a) != NUMBER.findall(b):
        return False
    return min(len(a), len(b)) > 3 and abs(len(a) - len(b)) < 4 and fuzz.ratio(a, b) >= least
