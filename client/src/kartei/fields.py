"""Field normalisation, plausibility checks and agreement between readings.

Field names follow the Kern & Vanberg dataset so both can be compared directly.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace

FIELDS = (
    "nachname", "vorname", "geb_datum", "geb_ort", "beruf_stand",
    "nsdap_mitgl_nr", "nsdap_mitgl_nr_alt", "aufn_beantragt", "aufn_eingetr",
    "wohnort", "strasse", "hausnummer", "ortsgr", "gau",
)
# What happened to the membership later. Few cards say anything here, and it is written freely, so these
# never hold up a card. Readings made before prompt read-3 were not asked for them.
NOTES = ("austritt", "wiedereintritt", "wehrmacht", "gestorben")
# Some people were given a new number; the struck-out one goes into nsdap_mitgl_nr_alt.
NUMBERS = ("nsdap_mitgl_nr", "nsdap_mitgl_nr_alt")
# The fields that identify a person; accuracy is judged on these.
CORE = ("nachname", "vorname", "geb_datum", "nsdap_mitgl_nr")
DATE_FIELDS = {"geb_datum", "aufn_beantragt", "aufn_eingetr"}

# Someone born after 1927 was under 18 in 1945. Such cards are not impossible,
# but the year is far more often a misread digit.
LATEST_LIKELY_BIRTH_YEAR = 1927
EARLIEST_LIKELY_BIRTH_YEAR = 1840

MONTHS = {
    m: i + 1
    for i, ms in enumerate(
        ("jan", "feb", "mar mär mrz", "apr", "mai", "jun", "jul", "aug", "sep", "okt", "nov", "dez")
    )
    for m in ms.split()
}


ROMAN = {r: i + 1 for i, r in enumerate("i ii iii iv v vi vii viii ix x xi xii".split())}
# Models sometimes answer with Cyrillic or Greek letters that look Latin.
LOOKALIKES = str.maketrans("АВЕКМНОРСТХІЈаеорсухіјΑΒΕΖΗΙΚΜΝΟΡΤΥΧο", "ABEKMHOPCTXIJaeopcyxijABEZHIKMNOPTYXo")


def parse_date(raw: str, birth: bool = False) -> tuple[int, int | None, int | None] | None:
    """Parse '14.2.99', '1. Mai 1933', '05.1933' or '1933' to (year, month, day)."""
    s = raw.strip().lower()
    s = re.sub(r"[a-zä]+", lambda m: f" {ROMAN.get(m[0]) or MONTHS.get(m[0][:3], 'x')} ", s)
    if "x" in s:
        return None
    n = re.findall(r"\d+", s)
    if not 1 <= len(n) <= 3 or len(n[-1]) not in (2, 4):
        return None
    if len(n) == 1 and len(n[0]) != 4:
        return None
    year = int(n[-1])
    if len(n[-1]) == 2:
        # No card is later than 1945; for births '27' is 1927 and '74' is 1874.
        year += 1900 if year <= 45 else 1800
        if not birth and year < 1900:
            return None
    month = int(n[-2]) if len(n) > 1 else None
    day = int(n[0]) if len(n) == 3 else None
    if month is not None and not 1 <= month <= 12:
        return None
    if day is not None and not 1 <= day <= 31:
        return None
    return year, month, day


MONTH = (r"\b(?:jan(?:uar)?|febr?(?:uar)?|märz?|mrz|apr(?:il)?|mai|juni?|juli?|aug(?:ust)?|sept?(?:ember|b?r)?|okt(?:ober|b?r)?"
         r"|nov(?:ember|b?r)?|dez(?:ember|b?r)?)(?![a-zäöüß])")
# "IX. 33", but not the "v." of "v. 28.11.36": a single i or v is a month only after a day.
ROMAN_MONTH = r"\b(?:x?i{2,3}|xi|i[vx]|vi{1,3}|x|(?<=\d\.)[iv]|(?<=\d\. )[iv])\b(?=[\s./]*\d{2})"
ODD_MONTH = r"\b(?:jan|feb|mär|mar|mrz|apr|mai|jun|jul|aug|sep|okt|nov|dez|dec)[a-zäöüß]*[\s.]*(?=\d{2})"
# Notes with the same date can still say opposite things.
KINDS = {
    "austritt": (("expelled", r"aus(?:ge)?schl"), ("dropped", r"gestr"), ("deleted", r"gel[oö]sch"),
                 ("void", r"ung[uü]ltig|aufgehoben|zur[uü]ckgen")),
    "wiedereintritt": (("asked", r"beantr|antrag|gesuch"), ("granted", r"genehm|bewill"), ("refused", r"abgel|abgew|verweig")),
    "wehrmacht": (("left", r"\babg|ruht|einber|eingez|einger|\bzur (?:w|r)"),
                  ("back", r"\bzug|zur[uü]ck|r[uü]ckk|entl|\bvon (?:der )?(?:w|r)")),
    "gestorben": (),
}


def note_key(field: str, raw: str) -> str | None:
    """Notes are the same if they name the same dates and numbers and the same kind of leaving.

    Readers rarely agree on every abbreviation around them ("u. A.", "lt. RL")."""
    s = raw.lower()
    found = re.findall(f"{MONTH}|{ROMAN_MONTH}|\\d+", s)
    numbers = [str(ROMAN.get(t) or MONTHS[t[:3]]) if t.isalpha() else t.lstrip("0") for t in found]
    numbers = [n[2:] if len(n) == 4 and n.startswith("19") else n for n in numbers if n]
    kinds = [k for k, words in (("struck", r"struck out"), *KINDS[field]) if re.search(words, s)]
    if re.search(ODD_MONTH, re.sub(MONTH, "", s)):  # perhaps a month in an unknown spelling: nothing may be left out
        numbers = [re.sub(r"[^a-z0-9äöüß]+", "", s)]
    if not numbers:
        if field == "gestorben":
            return " ".join([*kinds, "dead"])  # often only a sign
        if "[unclear]" in s:
            return None
        numbers = [re.sub(r"[^a-z0-9äöüß]+", "", s)]
    return " ".join([*kinds, *numbers]).strip() or None


def normalise(field: str, raw: str | None) -> str | None:
    """Canonical form used only for comparing readings, never for publication."""
    if field in NOTES and raw and raw.strip().lower() not in ("", "[unclear]"):
        return note_key(field, raw.strip().translate(LOOKALIKES))
    if raw is None or not raw.strip() or "[unclear]" in raw.lower():
        return None
    raw = raw.translate(LOOKALIKES)
    if field in DATE_FIELDS:
        d = parse_date(raw, birth=field == "geb_datum")
        if d:
            return "-".join(f"{p:02d}" for p in d if p is not None)
    if field in NUMBERS:
        return re.sub(r"\D", "", raw).lstrip("0") or None
    s = raw.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    if field == "strasse":
        s = re.sub(r"str(asse|\.)?(?=\W|$)", "str", s)
    return re.sub(r"[^a-z0-9]+", "", s) or None


def flags(card: dict[str, str]) -> dict[str, str]:
    """Implausible values by field. A flag asks for another independent reading;
    it never deletes or rewrites the value."""
    out: dict[str, str] = {}
    raw = card.get("geb_datum")
    birth = parse_date(raw, birth=True) if raw else None
    if raw and birth is None:
        out["geb_datum"] = "unreadable_date"
    elif birth and birth[0] > LATEST_LIKELY_BIRTH_YEAR:
        out["geb_datum"] = "under_18_in_1945"
    elif birth and birth[0] < EARLIEST_LIKELY_BIRTH_YEAR:
        out["geb_datum"] = "birth_too_early"
    raw = card.get("aufn_eingetr")
    if raw:
        joined = parse_date(raw)
        if joined is None:
            out["aufn_eingetr"] = "unreadable_date"
        elif not 1919 <= joined[0] <= 1945:
            out["aufn_eingetr"] = "outside_party_years"
        elif birth and joined[0] - birth[0] < 17:
            out.setdefault("geb_datum", "joined_under_17")
    number = normalise("nsdap_mitgl_nr", card.get("nsdap_mitgl_nr"))
    if number and len(number) > 8:
        out["nsdap_mitgl_nr"] = "too_many_digits"
    return out


@dataclass(frozen=True)
class Reading:
    contributor: str
    family: str  # model lineage, e.g. "google" for both Gemini and Gemma; "human"
    card: dict[str, str]


def person(contributor: str) -> str:
    """The project owner may read a card with two models: "id+family" is such a reading."""
    return contributor.partition("+")[0]


def one_person(field: str, readings: list[Reading]) -> bool:
    """Whether an agreed value rests on two models that the same person ran."""
    return decide(field, [replace(r, contributor=person(r.contributor)) for r in readings])[0] != "agreed"


def independent(a: Reading, b: Reading) -> bool:
    if a.contributor == b.contributor:
        return False
    return a.family != b.family or a.family == "human"


def decide(field: str, readings: list[Reading]) -> tuple[str, str | None]:
    """Return (status, value): 'agreed', 'disputed', 'single' or 'empty'.

    Agreement needs two independent readings. If two different values both have
    independent support, the field stays disputed. A flagged value needs three
    readings, at least two of them independent, because models share habits
    such as misreading the same digit.
    """
    groups: dict[str, list[Reading]] = {}
    for r in readings:
        key = normalise(field, r.card.get(field))
        if key:
            groups.setdefault(key, []).append(r)
    if not groups:
        return "empty", None

    def supported(rs: list[Reading]) -> bool:
        pair = any(independent(a, b) for i, a in enumerate(rs) for b in rs[i + 1 :])
        flagged = any(field in flags(r.card) for r in rs)
        return pair and (not flagged or len({r.contributor for r in rs}) >= 3)

    ok = [rs for rs in groups.values() if supported(rs)]
    if len(ok) == 1:
        best = min(ok[0], key=lambda r: "[unclear]" in r.card[field].lower())  # notes may agree in spite of a gap
        return "agreed", best.card[field].strip().translate(LOOKALIKES)
    if len(readings) == 1:
        return "single", readings[0].card[field].strip().translate(LOOKALIKES)
    return "disputed", None
