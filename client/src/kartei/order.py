"""The order of cards on a film, as evidence for surnames (docs/grounding.md).

Cards are filed by surname, so a reading must fit between its neighbours. The order
only chooses between surnames that somebody read; it never supplies one.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_right

LETTERS = 3  # with distant neighbours, only the beginning is compared
WHOLE = 99
APART = 3  # in a finished reel, skip the nearest names: single cards may be filed slightly wrong
ENOUGH = 4  # names in order needed before the film says anything
SOUNDS = (("ae", "a"), ("oe", "o"), ("ue", "u"), ("ph", "f"), ("th", "t"), ("dt", "t"), ("ck", "k"), ("tz", "z"), ("y", "i"), ("ie", "i"), ("v", "f"),
          ("c", "k"), ("ai", "ei"), ("ah", "a"), ("eh", "e"), ("oh", "o"), ("uh", "u"), ("ih", "i"))


def key(surname: str | None) -> str:
    """Filing form: ä = ae as in a telephone book, without "von" and the like."""
    s = re.sub(r"\[.*?\]", "", surname or "").strip()
    s = re.sub(r"^(v\.|von|van|de|zu|dr\.?)\s+", "", s, flags=re.I).lower().replace("ß", "ss")
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue")):
        s = s.replace(a, b)
    return re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", s))


def sound(k: str) -> str:
    for a, b in SOUNDS:
        k = k.replace(a, b)
    return re.sub(r"d$", "t", re.sub(r"(.)\1+", r"\1", k))


def in_order(names: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """The longest run of names that is in order. Misread names drop out."""
    names = [x for x in sorted(names, key=lambda x: x[0]) if key(x[1])]
    tails: list[str] = []
    ends: list[int] = []
    before: list[int | None] = []
    for i, (_, name) in enumerate(names):
        k = key(name)
        at = bisect_right(tails, k)
        before.append(ends[at - 1] if at else None)
        tails[at : at + 1] = [k]
        ends[at : at + 1] = [i]
    run, i = [], ends[-1] if ends else None
    while i is not None:
        run.append(names[i])
        i = before[i]
    return run[::-1]


class Film:
    """Surnames known so far on one reel: (frame, surname) pairs that readers agree on.

    Once the reel is `finished`, neighbours are close and the whole name counts."""

    def __init__(self, names: list[tuple[int, str]], finished: bool = False):
        self.names = in_order(names)
        self.letters, self.apart = (WHOLE, APART) if finished else (LETTERS, 1)

    def neighbours(self, frame: int) -> tuple[tuple[int, str], tuple[int, str]] | None:
        """The nearest known names before and after, or None if there are too few to tell."""
        if len(self.names) < ENOUGH:
            return None
        before = [x for x in self.names if x[0] < frame]
        after = [x for x in self.names if x[0] > frame]
        n = self.apart
        return (before[-n], after[n - 1]) if min(len(before), len(after)) >= n else None

    def fits(self, frame: int, surname: str) -> bool | None:
        """True or False if plain and phonetic order say the same, otherwise None."""
        around = self.neighbours(frame)
        k = key(surname)
        if not around or not k:
            return None
        low, high = (key(name) for _, name in around)
        n = self.letters
        plain = low[:n] <= k[:n] <= high[:n]
        a, b = sorted((sound(low), sound(high)))
        heard = a[:n] <= sound(k)[:n] <= b[:n]
        return plain if plain == heard else None

    def choose(self, frame: int, surnames: list[str]) -> str | None:
        """The one surname that fits, if all others clearly do not. Needs at least two to choose from."""
        verdicts = [self.fits(frame, s) for s in surnames]
        if len(surnames) < 2 or None in verdicts or verdicts.count(True) != 1:
            return None
        return surnames[verdicts.index(True)]

    def evidence(self, frame: int) -> dict:
        (a, before), (b, after) = self.neighbours(frame)
        return {"after": {"frame": a, "surname": before}, "before": {"frame": b, "surname": after}}
