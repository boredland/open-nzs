"""Make a smaller download from the full one: one edition per place, the one nearest 1938.

Usage: python tools/small_address_books.py address-books.zip address-books-small.zip

General address books come before telephone books, and those before books of a trade. Volumes of one
edition stay together. A fragment does not beat a complete book of nearly the same year,
and a text that the library misread throughout (see `note`) counts as five years further away.
"""

import csv
import io
import re
import sys
import zipfile
from collections import defaultdict

TOP = "address-books/"


def rank(title: str) -> int:
    return 0 if re.search(r"/Adressbuch \d", title) else 1 if "elefonbuch" in title else 2


def pick(rows: list[dict]) -> list[dict]:
    places = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        title = r["title"].split(" | ")[0]
        edition = re.sub(r"/Band \d+$", "", title)
        volumes = places[re.split(r"[/(]", title)[0].strip()][edition]
        if title not in volumes or int(r["characters"]) > int(volumes[title]["characters"]):
            volumes[title] = r  # the same volume from two sources: the longer text
    out = []
    for editions in places.values():
        best = min(rank(e) for e in editions)
        some = [(max(abs(int(r["year"]) - 1938) + 5 * bool(r["note"]) for r in v.values()), -sum(int(r["characters"]) for r in v.values()), list(v.values()))
                for e, v in editions.items() if rank(e) == best]
        whole = [s for s in some if -s[1] * 3 >= max(-o[1] for o in some if abs(o[0] - s[0]) <= 3)]
        out += min(whole, key=lambda s: s[:2])[2]
    return sorted(out, key=lambda r: r["file"])


def main():
    with zipfile.ZipFile(sys.argv[1]) as full, zipfile.ZipFile(sys.argv[2], "w", zipfile.ZIP_DEFLATED) as small:
        rows = list(csv.DictReader(io.TextIOWrapper(full.open(TOP + "index.csv"), "utf-8")))
        chosen = pick(rows)
        stems = {r["file"].removesuffix(".txt") for r in chosen}
        text = io.StringIO()
        w = csv.DictWriter(text, rows[0].keys(), lineterminator="\n")
        w.writeheader()
        w.writerows(chosen)
        small.writestr(TOP + "index.csv", text.getvalue())
        note = "\nThis is the small download: one edition per place, the one nearest 1938.\n"
        small.writestr(TOP + "README.md", full.read(TOP + "README.md").decode() + note)
        for name in full.namelist():
            if re.sub(r"(\.part\d+)?\.txt$", "", name.removeprefix(TOP)) in stems and name.endswith(".txt"):
                small.writestr(name, full.read(name))
        print(len(chosen))


if __name__ == "__main__":
    main()
