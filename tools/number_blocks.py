"""Measure which member numbers belong to which admission month, for client/src/kartei/numbers.json.

    cd client && uv run python ../tools/number_blocks.py ../data/film ../data/book_cards

Each folder has a readings.jsonl. Only cards count on which two model families read the same
number and the same date. The output holds ranges, no data about single cards."""

import collections
import json
import re
import sys
from pathlib import Path

from kartei import gold, numbers
from kartei.fields import normalise


def pairs(folders):
    """(folder, reel, frame, card, number, date) for every card with both values agreed."""
    for folder in folders:
        cards = collections.defaultdict(dict)
        for line in (Path(folder) / "readings.jsonl").open():
            r = json.loads(line)
            if "cards" in r:
                cards[r["reel"], r["frame"]][r["family"]] = r["cards"]
        for (reel, frame), read in cards.items():
            longest = max(read.values(), key=len)
            aligned = [[x[1] for x in gold.pair_cards(longest, c)] for c in read.values()]
            for i in range(len(longest)):
                found = []
                for field in ("nsdap_mitgl_nr", "aufn_eingetr"):
                    votes = collections.Counter(v for a in aligned if a[i] and (v := normalise(field, a[i].get(field))))
                    found += [v for v, n in votes.most_common(1) if n >= 2]
                if len(found) == 2 and re.fullmatch(r"19\d\d-\d\d(-\d\d)?", found[1]):
                    yield folder, reel, frame, i, *found


def table(rows) -> dict:
    months = collections.defaultdict(list)
    for *_, number, date in rows:
        months[date[:7]].append(int(number))
    return {m: r for m, found in sorted(months.items()) if (r := numbers.ranges(found))}


if __name__ == "__main__":
    rows = list(pairs(sys.argv[1:]))
    out = Path(numbers.__file__).with_name("numbers.json")
    out.write_text("{\n" + ",\n".join(f'  "{m}": {json.dumps(r)}' for m, r in table(rows).items()) + "\n}\n")
    print(f"{len(rows)} cards, {len(table(rows))} months -> {out}")
