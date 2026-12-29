"""Split the volumes of the Reichs-Telefonbuch into towns (docs/address-books.md).

One volume covers thousands of towns in alphabetical order. The running head of a page names the
first and last one ("Nauen: Voigt — Naujeningken: Kreissparkasse"), so a heading on the page only has
to be told apart from the few towns between them. The register in the first volume lists all towns
with an exchange, and the villages that belong to each.
"""

from __future__ import annotations

import html
import re
from bisect import bisect_left, bisect_right
from collections import Counter

from rapidfuzz import fuzz

TITLE = re.compile(r"reichs-?telefonbuch", re.I)
REST = 110
SURE = 80  # of 100, for a town in a running head or heading
AROUND = 6  # pages on each side that a running head has to agree with
DASH = r"[-—–■]+"
NUMBER = re.compile(r"^[^A-Za-zÄÖÜäöüß]*(?:[A-ZÄÖÜ][A-Za-z.]{1,5} ?\d[\d ]*)?[^A-Za-zÄÖÜäöüß]*")
PERSON = re.compile(r"(?:(?:v|von|zur|van|de|Frhr|Graf)\b\.? ?(?:d\. )?)?([A-ZÄÖÜ][a-zäöüß]{2,}(?:-[A-ZÄÖÜ][a-zäöüß]+)?)"
                    r"(?: (?:sen|jr|jun)\.?| [IV]+\.?)?, ?(?=[A-ZÄÖÜ])(.+)")

HOURS = re.compile(r"[Uu]nunter|\b[WS]\. ?\d|chener|Dienst\b")


def letters(s: str) -> str:
    """A town for sorting and comparing: "Frankfurt a. M." and "Nauen (Mark)" become "frankfurt" and "nauen"."""
    s = re.sub(r"[(\[\\].*| (?:[a-z]\.|üb\.|bei |am |an |im |in |ob ).*", "", s.strip())
    s = s.lower().replace("ß", "ss")
    for a, b in (("ä", "a"), ("ö", "o"), ("ü", "u")):
        s = s.replace(a, b)
    return re.sub(r"[^a-z]", "", s)


def volume(text: str) -> list[tuple[int, list[str]]]:
    """(page number, lines) of a text."""
    found = re.split(r"(?m)^=== page (\d+) ===\n?", html.unescape(text))
    return [(int(n), [x.strip() for x in t.splitlines() if x.strip()]) for n, t in zip(found[1::2], found[2::2])]


def is_register(lines: list[str]) -> bool:
    return sum(" s. " in x for x in lines) > max(40, len(lines) / 4)


def register(volumes) -> tuple[dict[str, str], dict[str, set[str]], dict[str, str]]:
    """Towns with an exchange (letters -> name), villages (letters -> letters of their exchanges) and their names."""
    names, seen, villages, called = {}, Counter(), {}, {}
    for pages in volumes:
        for _, lines in pages:
            if not is_register(lines):
                continue
            for line in lines:
                if m := re.match(r"([A-ZÄÖÜ][^.]*?(?:\([^)]*\))?[^.]*?) s\. ([A-ZÄÖÜ].{2,})", line):
                    for town in re.split(r" u\. ", m[2]):
                        town = town.strip(" .,")
                        if len(k := letters(town)) > 2:
                            seen[k] += 1
                            names.setdefault(k, Counter())[re.split(r" [(]| [a-z]\.", town)[0]] += 1
                            villages.setdefault(v := letters(m[1]), set()).add(k)
                            called.setdefault(v, re.split(r" ?[(]| [a-z]\.", m[1])[0])
                elif m := re.match(r"([A-ZÄÖÜ][\w ()-]{2,}?)[ .,„]*(?:\. ?\.|\d{2,4}$)", line):
                    if len(k := letters(m[1])) > 2:
                        seen[k] += 2
                        names.setdefault(k, Counter())[re.split(r" [(]| [a-z]\.", m[1])[0].strip()] += 1
    towns = {k: names[k].most_common(1)[0][0] for k, n in seen.items() if n > 1}
    return towns, {v: t & towns.keys() for v, t in villages.items() if len(v) > 3 and t & towns.keys()}, called


class Towns:
    """All towns with an exchange, in alphabetical order."""

    def __init__(self, names: dict[str, str]):
        self.names, self.order = names, sorted(names)

    def match(self, s: str, low: str = "", high: str = "zzzz") -> str | None:
        """The town that `s` is or begins with, from `low` to `high`."""
        if len(k := letters(s)) < 3:
            return None
        if k in self.names and low <= k <= high:
            return k
        some = self.order[bisect_left(self.order, low):bisect_right(self.order, high)]
        if len(some) > 400:  # nothing known about the page yet: at least the first letter counts
            some = [t for t in some if t[0] == k[0]]
        best = max(((fuzz.ratio(k, t), t) for t in some), default=(0, ""))
        return best[1] if best[0] >= SURE else None


def head(lines: list[str], towns: Towns) -> tuple[str | None, str | None]:
    """First and last town of a page as its running head names them, each None if missing or unreadable."""
    # Mostly at the top; some texts have it between two columns, where only the full form is safe
    inside = [x for x in lines[6:-2] if re.match(rf"[^:,]{{3,60}}: ?[^:,]* {DASH} ", x) and len(x) < 90]
    for line in lines[:6] + lines[-2:] + inside:
        line = re.sub(r"\(?Ba[nu]?[dH] [^)]{1,5}\)( ?\d+)?.*?$" if re.search(r"\w.*: .*\(Ba", line) else
                      r"^.{0,8}\(?Ba[nu]?[dH] [^)]{1,5}\)|^\W*Teil I*[.-]*", "", line)
        line = re.sub(r"^[\d\W]+", "", line)
        m = re.match(rf"([^:,\d]{{3,40}}):([^:]*?)(?:\s*{DASH}\s*([^:]{{3,40}})(:.*)?)?$", line)
        if not m:
            continue
        first = towns.match(m[1])
        # Without a colon it may be a surname in the same town: "Berlin: Drescher — Driesch"
        last = towns.match(m[3], first or "") if m[3] and m[4] else None
        if first or last:
            return first, last
    return None, None


def firsts(heads: list[tuple]) -> list[str | None]:
    """The first town of each page. One that stands alone must fit the alphabetical order around it."""
    out = []
    for i, (h, last) in enumerate(heads):
        before = [x for x, _ in heads[max(0, i - AROUND):i] if x]
        after = [x for x, _ in heads[i + 1:i + 1 + AROUND] if x]
        fits = sum(x <= h for x in before) + sum(x >= h for x in after) if h else 0
        out.append(h if h and (last or fits * 3 >= 2 * len(before + after)) else None)
    return out


def persons(lines: list[str]):
    """(line number, surname, rest) of the people on a page. Firms and offices are left out."""
    for i, line in enumerate(lines):
        if not (m := PERSON.match(NUMBER.sub("", line, count=1))):
            continue
        rest = m[2]
        for more in lines[i + 1:i + 2]:
            if re.search(r"\d", rest) or re.match(r"\W*\d", more) or PERSON.match(more) or not re.search(r"[,-]$", rest):
                break
            rest = rest[:-1] + more if rest.endswith("-") else f"{rest} {more}"
        yield i, m[1], rest[:REST].strip(" ,")


def heading(line: str) -> str:
    """The town in a heading, without the hours of service: "Nauendorf (Saalkreis) W. 8-20"."""
    return re.split(r" ?[(\\{|<]| [WS]\. ?\d| Ununter| [a-z]\.|\d", line)[0]


def again(people: list[tuple]) -> set[int]:
    """Lines where the surnames start over in the alphabet, so a new town begins."""
    first = [letters(p[1])[:1] for p in people]
    return {people[i][0] for i in range(3, len(people) - 2)
            if sorted(first[i - 3:i])[1] > sorted(first[i:i + 3])[1] and first[i] < first[i - 1]}


def parts(lines: list[str], people: list[tuple], low: str, high: str, towns: Towns) -> list[tuple[int, str | None]]:
    """(first line, town) of every stretch of a page that belongs to one town. None: the heading is unreadable."""
    if low == high:
        return []
    out, at, restart = [], low, again(people)
    for k, line in enumerate(lines[1:], 1):
        # A heading has no number in front and no comma after the name
        t = None
        if re.match(r"[A-ZÄÖÜ][a-zäöüß]", line) and not re.match(r"[^\d(\\]*,", line):
            t = towns.match(heading(line), at, high)
            if t == at and out and out[-1][1] == t:
                continue
        if t and t != at:
            out.append((k, t))
            at = t
        elif HOURS.search(line) and not PERSON.match(NUMBER.sub("", line, count=1)) or k in restart and not (
                out and k - out[-1][0] < 6):
            out.append((k, None))
    return out


def entries(pages, towns: Towns, villages: dict[str, set[str]]):
    """Yield (town or village, page, surname, rest). Pages without a town (register, trades) give nothing."""
    own = {}  # exchange -> its villages
    for v, exchanges in villages.items():
        for t in exchanges:
            own.setdefault(t, set()).add(v)
    pages = [(n, lines) for n, lines in pages if not is_register(lines)]
    heads = [head(lines, towns) for _, lines in pages]
    start = firsts(heads)
    # Stretches of one town, which may go on over many pages
    stretches, town = [], None
    for i, (n, lines) in enumerate(pages):
        near = range(max(0, i - AROUND), min(len(pages), i + 1 + AROUND))
        if not any(start[k] or heads[k][1] for k in near):
            town = None  # adverts and the trade section
            continue
        before = heads[i - 1][1] if i and start[i - 1] else None
        low = start[i] or town or before
        if not low:
            continue
        ahead = next((start[k] for k in near if k > i and start[k]), None)
        high = max(low, heads[i][1] or (ahead if ahead and ahead >= low else low))
        people = list(persons(lines))
        if not stretches or start[i] and stretches[-1][0] != start[i]:
            stretches.append((low, low, high, []))
        begins = dict(parts(lines, people, low, high, towns))
        at = low
        for line in range(len(lines)):
            if line in begins:
                at = begins[line] or at
                stretches.append((begins[line], at, high, []))
            if people and people[0][0] == line:
                stretches[-1][3].append((n, *people.pop(0)[1:]))
        town = at
        if stretches[-1][0] is None and ahead and ahead != at:
            town = ahead
    for town, low, high, people in stretches:
        ends = [letters(rest.rsplit(",", 1)[-1]) for _, _, rest in people]
        town = settle(town, low, high, [e for e in ends if e in villages], own, towns, len(people))
        if town:
            for (n, surname, rest), end in zip(people, ends):
                yield (end if end in own.get(town, ()) else town), n, surname, rest


def settle(town: str | None, low: str, high: str, ends: list[str], own: dict, towns: Towns, size: int) -> str | None:
    """The town of a stretch, checked against the villages its lines end with."""
    fits = lambda t: sum(e == t or e in own.get(t, ()) for e in ends)  # noqa: E731
    if town and (len(ends) < 4 or fits(town) * 3 >= len(ends)):
        return town
    some = towns.order[bisect_left(towns.order, low):bisect_right(towns.order, high)]
    best = sorted(((fits(t), t) for t in some), reverse=True)[:2]
    if best and best[0][0] >= 3 and best[0][0] * 2 >= len(ends) and (len(best) == 1 or best[0][0] >= 2 * best[1][0]):
        return best[0][1]
    # In a large town many lines end with a street or trade that is also the name of some village
    return town if town and len(ends) * 8 < size else None
