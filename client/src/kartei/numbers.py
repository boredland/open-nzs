"""Does a member number fit the admission date on the same card?

Numbers were given out in blocks, so nearly all cards of one admission month fall into a few
ranges. `numbers.json` holds those ranges, measured by `tools/number_blocks.py`. There are true
exceptions (people who kept an old number when they rejoined), so a number outside the ranges
is only a reason to look again, never proof of a mistake."""

from __future__ import annotations

import json
from importlib.resources import files

GAP = 150_000  # numbers further apart than this belong to different ranges
MARGIN = 100_000
# Models share mistakes: a worn stamp turns 4757642 into 1757642, a pale digit gets lost.
# So a few numbers close together do not make a range yet.
AT_LEAST = 3
SHARE = 0.03
ENOUGH = 10  # cards of a month needed before the table says anything about it


def ranges(numbers: list[int]) -> list[list[int]]:
    """Ranges that hold most numbers of one month, or [] if there are too few cards."""
    if len(numbers) < ENOUGH:
        return []
    groups: list[list[int]] = []
    for n in sorted(numbers):
        if groups and n - groups[-1][-1] <= GAP:
            groups[-1].append(n)
        else:
            groups.append([n])
    return [[max(1, g[0] - MARGIN), g[-1] + MARGIN] for g in groups
            if len(g) >= max(AT_LEAST, SHARE * len(numbers))]


BLOCKS: dict[str, list[list[int]]] = json.loads((files("kartei") / "numbers.json").read_text())


def fits(number: str | None, joined: tuple | None, blocks: dict | None = None) -> bool | None:
    """`number` as digits, `joined` as (year, month, ...). None: the table cannot tell."""
    if not number or not joined or len(joined) < 2 or not joined[1]:
        return None
    known = (BLOCKS if blocks is None else blocks).get(f"{joined[0]}-{joined[1]:02d}")
    return any(a <= int(number) <= b for a, b in known) if known else None
