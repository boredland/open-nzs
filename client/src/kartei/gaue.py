"""The NSDAP's Gaue, as evidence for the Gau on a card (docs/grounding.md).

Cards abbreviate as they like: "Südhann.-Br.", "Hal.Mers.", "Sud.Land". `gau` says which Gau is meant.
Readings that mean the same Gau agree, even if they are spelled differently.
"""

from __future__ import annotations

import re
from functools import cache

from rapidfuzz import fuzz

from .books import plain
from .fields import normalise

# All names a Gau had between 1925 and 1945, and the other entries at that place. Renamed Gaue keep both names,
# because the card says one of them. The parts of a name can be shortened one by one.
GAUE = """Baden|Baden-Elsaß|Bayerische Ostmark|Bayreuth|Berlin|Groß-Berlin|Berlin-Brandenburg|Brandenburg|Mark Brandenburg|Burgenland|Danzig|Danzig-Westpreußen
Düsseldorf|Essen|Franken|Mittelfranken|Oberfranken|Unterfranken|Mainfranken|Halle-Merseburg|Hamburg|Hannover-Ost|Ost-Hannover|Hannover-Süd|Süd-Hannover-Braunschweig
Hannover-Nord|Hessen|Hessen-Darmstadt|Hessen-Nassau|Hessen-Nassau-Nord|Hessen-Nassau-Süd|Kärnten|Koblenz-Trier|Moselland|Köln-Aachen|Kurhessen|Kurmark
Magdeburg-Anhalt|Mecklenburg|Mecklenburg-Lübeck|München-Oberbayern|Groß-München|Oberbayern|Oberbayern-Schwaben|Niederbayern|Niederbayern-Oberpfalz|Oberpfalz
Niederdonau|Oberdonau|Niederösterreich|Oberösterreich|Österreich|Ostmark|Niederschlesien|Oberschlesien|Mittelschlesien|Schlesien|Ostpreußen|Westpreußen|Pommern
Rheinland|Rheinland-Süd|Rheinpfalz|Pfalz|Pfalz-Saar|Saarpfalz|Saarland|Saargebiet|Westmark|Ruhr|Bergisch-Land|Sachsen|Sachsen-Anhalt|Salzburg|Schleswig-Holstein|Schwaben|Steiermark
Sudetenland|Thüringen|Tirol|Tirol-Vorarlberg|Vorarlberg|Wartheland|Weser-Ems|Westfalen|Westfalen-Nord|Westfalen-Süd|Wien|Württemberg|Württemberg-Hohenzollern
Ausland|Auslandsorganisation|Generalgouvernement|Niederlande|Reichsleitung|Wehrmacht""".replace("\n", "|").split("|")
# Where a new word starts inside a name, because the cards write "Sud. Land" and "Nd. Schles."
INSIDE = (r"(?<=sudeten)(?=land)|(?<=nieder)(?=[a-z])|(?<=ober)(?=[a-z])|(?<=mittel)(?=[a-z])|(?<=unter)(?=franken)|(?<=main)(?=franken)|(?<=kur)(?=hessen)|(?<=saar)(?=pfalz)|(?<=ost)(?=preu)|(?<=west)(?=preu|mark)|"
          r"(?<=warthe)(?=land)|(?<=general)(?=gouv)")
OTHER = {"stmk": "Steiermark", "suedland": "Sudetenland", "sudld": "Sudetenland", "suedldg": "Sudetenland", "bo": "Bayerische Ostmark", "shbr": "Süd-Hannover-Braunschweig", "sh": "Schleswig-Holstein",
         "ao": "Auslandsorganisation", "gg": "Generalgouvernement", "warthegau": "Wartheland", "sudetengau": "Sudetenland", "bln": "Berlin",
         "pom": "Pommern", "bad": "Baden", "obb": "Oberbayern", "mfr": "Mittelfranken", "ufr": "Unterfranken", "ofr": "Oberfranken", "hbg": "Hamburg", "ktn": "Kärnten", "sa": "Sachsen", "saar": "Saargebiet", "sudeten": "Sudetenland",
         "wttbg": "Württemberg", "mfrk": "Mittelfranken", "rl": "Reichsleitung", "hallemfbg": "Halle-Merseburg", "suedhannover": "Süd-Hannover-Braunschweig",
         "suedhann": "Süd-Hannover-Braunschweig", "suedhan": "Süd-Hannover-Braunschweig", "suedhannov": "Süd-Hannover-Braunschweig"}
OTHER = {re.sub(r"([aou])e", r"\1", k): v for k, v in OTHER.items()}  # as _simple writes them

ALIKE = 75  # of 100, for a misread letter


def _simple(s: str) -> str:
    return re.sub(r"([aou])e", r"\1", plain(s))  # ue, oe and ae are often written for the umlauts, which plain() makes u, o and a


def _words(value: str) -> list[str]:
    value = re.sub(r"\[crossed-out:.*?\]", "", value)
    value = re.sub(r"^\W*(?:(?:Reichs)?[Gg]au(?:leitung)?|Ga)\b", "", value)
    value = re.sub(r"(?<=[a-zäöüß])(?=[A-ZÄÖÜ][a-zäöü])", " ", value)
    return [w for part in re.split(r"[\W\d_]+", value) if (w := re.sub("[^a-z]", "", _simple(part)))]


def _shape(name: str) -> tuple[list[str], re.Pattern]:
    words = [_simple(w) for part in re.split(r"[- ]", name.lower()) for w in re.split(INSIDE, part)]
    # A shortened word keeps its first letter and the order of the others: "Württbg.", "Mersebg."
    return words, re.compile("".join(f"({w[0]}{''.join(c + '?' for c in w[1:])})" for w in words))


SHAPES = {g: _shape(g) for g in GAUE}
WORDS = {w for words, _ in SHAPES.values() for w in words}


@cache
def gau(value: str) -> str | None:
    """The Gau an entry means, or None if that is not certain."""
    parts = _words(value)
    s = "".join(parts)
    if s in OTHER:
        return OTHER[s]
    gaps = {len("".join(parts[:i])) for i in range(1, len(parts))}
    fits = []
    for g, (words, shape) in SHAPES.items():
        if len(s) < 4 or not (m := shape.fullmatch(s)) or len(words) == 1 and s[:3] != words[0][:3]:
            continue
        # "Westf. N." is Westfalen-Nord and not a short Westfalen: a gap is only where a word begins. "Köln Trier" is not Koblenz-Trier.
        if gaps - {m.start(i + 1) for i in range(len(words))} or WORDS.intersection(parts) - set(words):
            continue
        # Written as one word, "Westend" could be Westfalen-Nord if single letters counted.
        if not gaps and re.search("[- ]", g) and min(map(len, m.groups())) < 3:
            continue
        fits.append((sum(map(len, words)) - len(s), g))
    fits.sort()
    # The name with the fewest letters left out wins if that is clear: "Hessen" could also be a very short "Hessen-Nassau"
    if not fits or len(fits) > 1 and fits[0][0] and fits[1][0] - fits[0][0] < 3:
        return None
    return fits[0][1]


def choose(readings: list[str | None]) -> str | None:
    """The reading to take if all of them mean the same Gau, or look like a misread spelling of it."""
    values = [v.strip() for v in readings if v and normalise("gau", v) and _words(v)]
    known = [v for v in values if gau(v)]
    if len(values) < 2 or len({gau(v) for v in known}) != 1:
        return None
    if not all(gau(v) or any(alike(v, k) for k in (*known, gau(known[0]))) for v in values):
        return None
    return max(known, key=lambda v: (known.count(v), len(v)))  # as most read it, else the fullest spelling


def alike(a: str, b: str) -> bool:
    a, b = "".join(_words(a)), "".join(_words(b))
    return min(len(a), len(b)) > 3 and fuzz.ratio(a, b) >= ALIKE


def settle(card: dict) -> None:
    """Decide a disputed Gau of a compared card: it becomes "supported"."""
    c = card.get("gau")
    if c and c["status"] == "disputed" and (value := choose(list(c["readings"].values()))):
        c |= {"status": "supported", "value": value, "evidence": {"kind": "gau"}}
