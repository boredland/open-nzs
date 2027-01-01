"""Look people up in address books, as evidence beside a reading (docs/address-books.md).

`build` turns the texts of the `address-books` branch into one SQLite file; `Books`
searches it. A book never supplies a value: it can only back one that somebody read.
"""

from __future__ import annotations

import csv
import re
import sqlite3
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from rapidfuzz import fuzz

from . import phone

ALPHABET = "abcdefghijklmnopqrstuvwxyz"
ENTRY = 110  # characters; what follows usually belongs to the next person
STREET_LIKE = 82  # of 100; tolerates typical misread letters
ORDER = ("address", "street", "trade")  # strongest first
SHORT = {"hch": "heinrich", "hr": "heinrich", "frdr": "friedrich", "fr": "friedrich", "gg": "georg", "ed": "eduard",
         "ad": "adolf", "wm": "wilhelm", "rieh": "richard", "herrn": "hermann", "jac": "jakob"}  # also as misread


def plain(s: str) -> str:
    s = s.lower().replace("ß", "ss").replace("ſ", "s")
    for a, b in (("ä", "a"), ("ö", "o"), ("ü", "u")):
        s = s.replace(a, b)
    return re.sub(r"[^a-z0-9 ]", "", s)


def key(surname: str) -> str:
    """Spelling for lookup: joins what Fraktur text recognition mixes up (f and long s) and ae/ä.

    Two readings with the same key cannot be told apart by a book."""
    s = re.sub(r"\[.*?\]", "", surname).lower()
    s = plain(s.replace("ae", "ä").replace("oe", "ö").replace("ue", "ü")).replace(" ", "")
    return re.sub(r"\d", "", s).replace("f", "s")


def place(s: str) -> str:
    """A town without what follows it: "Frankfurt am Main", "Kreis Moers"."""
    p = plain(re.split(r"[/(,]", s)[0]).strip()
    p = re.sub(r"^((land|stadt)?kreise?) (grafschaft )?", "", p)
    p = re.sub(r" (am|an|im|in|ob|und)( .*)?$", "", p)
    return "berlin" if re.match(r"(berlin|bln)\b", p) else p


def known_place(s: str, known) -> str | None:
    """The known town a card names, also with a district or river after it: "Köln-Deutz", "Halle a. S."."""
    if (p := place(s)) in known:
        return p
    words = plain(re.sub(r"[^\w]+", " ", s)).split()
    return next((p for n in range(len(words), 0, -1) if len(p := " ".join(words[:n])) > 3 and p in known), None)


def street(s: str) -> str:
    """The part of a street name that tells it apart, without a town letter in front ("K. ")."""
    s = re.sub(r"^\s*(?:[A-ZÄÖÜ][a-z]{0,2}\.|[A-Z]{1,2})\s*(?=[A-ZÄÖÜ0-9])", "", re.sub(r"\[.*?\]", "", s))
    s = plain(re.sub(r"\d.*", "", s)).replace(" ", "")
    return re.sub(r"(strasse|str|weg|platz|allee|ring|gasse)$", "", s)


def houses(card: dict) -> set[int]:
    """Every number in the address: "5/3" may be house 5, and the number is often in the street field."""
    return {int(n) for f in ("strasse", "hausnummer") for n in re.findall(r"\d+", card.get(f) or "")}


# --- building ---------------------------------------------------------------


# First names that stand in every book. `first_names` adds those of the books, with short forms and misread ones.
FIRST = frozenset("""adam adolf albert alexander alfred alois andreas anna anton arthur artur august auguste barbara bernhard berta bertha bruno
carl charlotte christian christine eduard elisabeth elise else emil emilie emma erich erna ernst erwin eugen ferdinand franz frieda
friedrich fritz georg gerhard gertrud gottlieb gustav hans hedwig heinrich heinz helene helmut herbert hermann hugo ida jakob johann
johanna johannes josef joseph julius karl karoline katharina klara konrad kurt lina ludwig luise margarete maria marie martha martin
max michael minna oskar otto paul paula pauline peter philipp reinhold richard robert rosa rudolf theodor walter werner wilhelm
wilhelmine willi willy""".split())
MANY = 15  # books that must have a word after the dash before it counts as a first name
NO_NAME = re.compile(r"(str|strasse|weg|allee|platz|gasse|ring|damm|markt|ufer)$")
DASH = re.compile(r"[-—–=„\"'|_.]{1,4}\s?")
WORD = re.compile(r"[A-ZÄÖÜ]{1,2}[a-zäöüßſ]{2,}[\wäöüß]*")


def _after_dash(paths: list[str]) -> set[str]:
    count = Counter()
    for p in paths:
        count.update(re.findall(r"^\s*[-—–=„]{1,4}\s?([A-ZÄÖÜ][a-zäöüß]+)", Path(p).read_text(errors="replace"), re.M))
    return {plain(w) for w, n in count.items() if n >= 3}


def first_names(found) -> frozenset[str]:
    """What follows the "same surname" dash in many books; `found` has one set of words per book."""
    count = Counter(w for words in found for w in words)
    return FIRST | {w for w, n in count.items() if n >= MANY}


def entries(text: str, first: frozenset[str] = FIRST):
    """Yield (page, surname, rest) from an alphabetical list.

    "— Hans, Tischler, ..." repeats the surname above it. Entries without a number are skipped.
    Lines also begin with the rest of an address ("Straße 5"), and recognition loses dashes. So a word is a
    surname if a first name follows or if it fits between the surnames around it; a first name that
    fits neither way stands behind a lost dash."""
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    found = []  # per line: dash, first word, does a first name follow, what follows the first word
    for line in lines:
        dash = DASH.match(line)
        start = dash.end() if dash else 0
        m = None if line.startswith("===") else WORD.match(line, start)
        after = re.match(r"\W*(?:(?:Dr|Prof|Frl|Frau)\W+)*([^\W\d_]+)", line[m.end():]) if m else None
        found.append((start, m and m[0], bool(after) and plain(after[1]) in first, m and line[m.end():]))
    # The next word that is surely a surname, seen from every line
    following, ahead = [None] * len(lines), None
    for i in range(len(lines) - 1, -1, -1):
        following[i] = ahead
        start, word, named, _ = found[i]
        if word and named and not start and (w := plain(word)) not in first and not NO_NAME.search(w):
            ahead = w

    def fits(word: str, i: int) -> bool:
        around = [x for x in (before, following[i]) if x]
        return (any(word[0] == x[0] for x in around) and (not before or before[:2] <= word[:2])
                and (not following[i] or word[:2] <= following[i][:2]))

    page = name = before = None
    for i, (line, (start, word, named, rest)) in enumerate(zip(lines, found)):
        if m := re.fullmatch(r"=== page (\d+) ===", line):
            page = int(m[1])
            continue
        w = plain(word or "")
        surname = w and (named or not start) and (not NO_NAME.search(w) or named) and (
            named and not start and w not in first or fits(w, i))
        if surname:
            name = word
            if named and w not in first:
                before = w
        elif name and (start or w in first):
            rest = line[start:]
        else:
            continue
        for more in lines[i + 1 : i + 3]:
            if re.match(r"===|[-—–=„]|[A-ZÄÖÜ][a-zäöüß]{2,}[\wäöüß]*,? [A-ZÄÖÜ]", more):
                break
            rest = rest.rstrip("¬- ") + more if rest.endswith(("¬", "-")) else f"{rest} {more}"
        rest = rest[:ENTRY].strip(" ,")
        if re.search(r"\d", rest) and len(key(name)) > 2:
            yield page, name, rest


def _read(job: tuple[list[str], frozenset[str]]) -> list[tuple]:
    paths, first = job
    text = "\n".join(Path(p).read_text(errors="replace") for p in paths)
    return [(key(name), page, name, rest) for page, name, rest in entries(text, first)]


def _volume(paths: list[str]) -> list:
    return phone.volume("\n".join(Path(p).read_text(errors="replace") for p in paths))


def _towns(job: tuple[list[str], dict, dict]) -> dict[str, list[tuple]]:
    paths, names, villages = job
    out: dict[str, list[tuple]] = {}
    for town, page, name, rest in phone.entries(_volume(paths), phone.Towns(names), villages):
        out.setdefault(town, []).append((key(name), page, name, rest))
    return out


def build(texts: Path, out: Path, first: int = 1920, last: int = 1955, workers: int = 6,
          private: Path | None = None) -> dict[str, int]:
    """Returns the number of books and entries. Books in `private` may not be published, not even single lines."""
    books = []
    for folder in filter(None, (texts, private)):
        with (folder / "index.csv").open() as f:
            books += [b | {"folder": folder} for b in csv.DictReader(f) if first <= int(b["year"]) <= last]
    tmp = out.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript("""
        CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT, place TEXT, year INTEGER, source TEXT, size INTEGER,
                            private INTEGER);
        CREATE TABLE entries (book INTEGER, key TEXT, page INTEGER, surname TEXT, rest TEXT);""")
    parts = []
    for b in books:
        base = b["folder"] / b["file"]
        more = sorted(base.parent.glob(f"{base.stem}.part*.txt"), key=lambda p: int(p.stem.rsplit("part", 1)[1]))
        parts.append([str(p) for p in (base, *more)])
    count = total = 0

    def add(title: str, town: str, b: dict, rows: list[tuple]) -> None:
        nonlocal count, total
        count, total = count + 1, total + len(rows)
        db.execute("INSERT INTO books VALUES (?,?,?,?,?,?,?)",
                   (count, title, town, int(b["year"]), b["source"], len(rows), b["folder"] == private))
        db.executemany("INSERT INTO entries VALUES (?,?,?,?,?)", ((count, *r) for r in rows))

    pairs = [(b | {"title": b["title"].split(" | ")[0]}, p) for b, p in zip(books, parts)]
    towns = [x for x in pairs if not phone.TITLE.search(x[0]["title"])]
    phones = [x for x in pairs if phone.TITLE.search(x[0]["title"])]
    with ProcessPoolExecutor(workers) as pool:
        first = first_names(pool.map(_after_dash, (p for _, p in towns)))
        for (b, _), rows in zip(towns, pool.map(_read, ((p, first) for _, p in towns))):
            add(b["title"], place(b["title"]), b, rows)
        names, villages, called = phone.register(pool.map(_volume, (p for _, p in phones)))
        for (b, _), found in zip(phones, pool.map(_towns, ((p, names, villages) for _, p in phones))):
            for town, rows in found.items():
                name = names.get(town) or called[town]
                add(f"{b['title']}: {name}", place(name), b, rows)
    db.execute("CREATE INDEX lookup ON entries (key, book)")
    db.commit()
    db.close()
    tmp.replace(out)
    return {"books": len(books), "entries": total}


# --- searching --------------------------------------------------------------


def near(k: str) -> set[str]:
    """The key itself and everything one letter away."""
    cut = [(k[:i], k[i:]) for i in range(len(k) + 1)]
    return ({k} | {a + b[1:] for a, b in cut if b} | {a + c + b for a, b in cut for c in ALPHABET}
            | {a + c + b[1:] for a, b in cut if b for c in ALPHABET})


class Books:
    def __init__(self, path: Path, places=None, akten=None):
        self.places, self.akten = places, akten  # places.py and files.py, which travel with the books
        self.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self.books = {r[0]: r[1:] for r in self.db.execute("SELECT id, title, year, source, size, private FROM books")}
        self.by_place: dict[str, list[int]] = {}
        for n, p in self.db.execute("SELECT id, place FROM books"):
            self.by_place.setdefault(p, []).append(n)

    def find(self, readings: list[dict]) -> list[dict]:
        """Matches for one person, given all readings of the card; strongest first, one per surname and kind.

        address  first name, street and house number fit
        street   first name and street fit
        trade    first name and occupation fit, and the surname is not common there"""
        def all_of(*fields):
            return [str(c[f]) for c in readings for f in fields if c.get(f)]

        ids = sorted({n for v in all_of("wohnort", "ortsgr") for n in self.by_place.get(known_place(v, self.by_place), [])})
        keys = {k for v in all_of("nachname") if len(k := key(v)) > 2}
        if not ids or not keys:
            return []
        first = {w[0] for v in all_of("vorname") if (w := plain(v).split()) and len(w[0]) > 2}
        streets = {s for v in all_of("strasse") if len(s := street(v)) > 3}
        numbers = set().union(*map(houses, readings))
        trades = {t[:5] for v in all_of("beruf_stand") if len(t := plain(v).replace(" ", "")) > 3 and "[" not in v}
        wanted = sorted(set().union(*map(near, keys)))
        rows, counts = [], Counter()
        marks = ",".join("?" * len(ids))
        for i in range(0, len(wanted), 500):
            some = wanted[i : i + 500]
            rows += self.db.execute(
                f"SELECT book, key, page, surname, rest FROM entries WHERE key IN ({','.join('?' * len(some))}) "
                f"AND book IN ({marks})", (*some, *ids)).fetchall()
        counts.update((r[0], r[1]) for r in rows)
        best: dict[tuple, dict] = {}
        for book, k, page, surname, rest in rows:
            kind = self._kind(rest, first, streets, numbers, trades)
            title, year, source, size, private = self.books[book]
            n = counts[book, k]
            common = n > 20 and n / size > 0.0003
            if not kind or kind == "trade" and common:
                continue
            hit = {"kind": kind, "surname": surname, "entry": rest, "common": common,
                   "book": title, "year": year, "page": page, "source": source}
            if private:
                hit["private"] = True
            old = best.get((kind, k))
            if not old or abs(year - 1938) < abs(old["year"] - 1938):
                best[kind, k] = hit
        return sorted(best.values(), key=lambda h: (ORDER.index(h["kind"]), h["surname"]))

    @staticmethod
    def _kind(rest: str, first, streets, numbers, trades) -> str | None:
        # The first name stands at the front, after a title at most. Elsewhere it is often
        # part of a street name (Friedrichstraße) or belongs to the next person.
        short = re.match(r"\W*(?:(?:Dr|Prof|Frl|Frau)\W+)*([A-ZÄÖÜ][a-zäöüß]{1,6})\.", rest)
        roads = [(plain(m[1]), int(m[2] or 0)) for m in
                 re.finditer(r"([A-ZÄÖÜ][a-zäöüß]{2,})\.[ -]{0,2}(?:Str|str|Pl|pl|Allee|allee|Weg|weg)[a-zäöüß]*\.?\W{0,2}(\d*)", rest)]
        rest = plain(rest).replace(" ", "")
        at = min((p for f in first if 0 <= (p := rest.find(f[:5])) <= 6), default=None)
        if at is None:
            s = short and plain(short[1])
            s = SHORT.get(s, s)
            if not s or len(s) < 3 or not any(f.startswith(s) for f in first):
                return None
            at = rest.find(plain(short[1]))
        after = rest[at + 3 :]
        found = False
        for s in streets:
            for road, number in roads:
                if s.startswith(road):
                    found = True
                    if number in numbers:
                        return "address"
            if hit := fuzz.partial_ratio_alignment(s, after, score_cutoff=STREET_LIKE):
                found = True
                n = re.search(r"\d+", after[hit.dest_end : hit.dest_end + 12])
                if n and int(n[0]) in numbers:
                    return "address"
        if found:
            return "street"
        return "trade" if any(t in after for t in trades) else None


def shareable(hit: dict) -> dict:
    """A match without the printed line if the book may not be published."""
    return {k: v for k, v in hit.items() if not hit.get("private") or k not in ("entry", "surname")}


def backed(values: list[str], hits: list[dict]) -> tuple[str, dict] | None:
    """The one surname among `values` (all different) that an address book backs, with the match.

    Only full address matches of names that are not common count, and only if no
    other value has one. Spellings nobody read are ignored: mostly misread letters in some other year."""
    full = {key(h["surname"]): h for h in hits if h["kind"] == "address"}
    fits = [v for v in values if key(v) in full]
    if len(fits) != 1 or full[key(fits[0])]["common"]:
        return None
    return fits[0], full[key(fits[0])]
