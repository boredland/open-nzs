"""List the published address books by place, with links to the text and to the library.

Usage: python tools/address_book_places.py data/address-books-branch

Writes places.csv next to index.csv; the page /books/ of the website reads it. Within a place, the edition
nearest 1938 comes first. Large books have several text files, with a space between the links.
"""

import csv
import re
import sys
from pathlib import Path
from urllib.parse import quote

# The full name of the branch, because the release tag is called address-books too
TEXTS = "https://raw.githubusercontent.com/boredland/open-nzs/refs/heads/address-books/"
FIELDS = ("place", "year", "title", "characters", "text", "note", "source")


def rows(folder: Path) -> list[dict]:
    out = []
    for r in csv.DictReader((folder / "index.csv").open()):
        first = folder / r["file"]
        if not first.exists():
            continue
        parts = sorted(first.parent.glob(f"{first.stem}.part*.txt"), key=lambda p: int(p.stem.rsplit("part", 1)[1]))
        out.append({"place": re.split(r"/", r["title"])[0].strip(), "year": r["year"], "title": r["title"], "characters": r["characters"],
                    "text": " ".join(TEXTS + quote(str(p.relative_to(folder))) for p in (first, *parts)),
                    "note": r["note"], "source": r["source"]})
    return sorted(out, key=lambda r: (r["place"].casefold(), abs(int(r["year"]) - 1938), r["title"]))


def main():
    folder = Path(sys.argv[1])
    with (folder / "places.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows(folder))


if __name__ == "__main__":
    main()
