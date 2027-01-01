"""Make a folder of links for `kartei books`: all texts as published, but the 12 volumes of the Reichs-Telefonbuch with the
library's text, to which phone.py is fitted (docs/address-books.md).

Usage: python tools/book_index_texts.py data/address-books-branch data/books-texts
"""

import csv
import re
import subprocess
import sys
from pathlib import Path

OLD = "f0a120e"  # commit of the address-books branch that still has the library's text of these volumes


def main(texts: Path, out: Path) -> None:
    def old(*args: str) -> bytes:
        return subprocess.run(["git", "-C", str(texts), *args], capture_output=True, check=True).stdout

    texts = texts.resolve()
    out.mkdir(parents=True)  # must be new, so nothing is overwritten
    with (texts / "index.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    before = old("ls-tree", "-r", "--name-only", OLD).decode().split("\n")
    for r in rows:
        book, folder = texts / r["file"], (out / r["file"]).parent
        folder.mkdir(parents=True, exist_ok=True)
        if "/Reichstelefonbuch" in r["title"]:
            pattern = re.compile(re.escape(r["file"].removesuffix(".txt")) + r"(\.part\d+)?\.txt")
            found = [f for f in before if pattern.fullmatch(f)]
            if not found:
                raise SystemExit(f"no older text of {r['title']}")
            for f in found:
                (out / f).write_bytes(old("show", f"{OLD}:{f}"))
        else:
            for p in (book, *book.parent.glob(book.stem + ".part*.txt")):
                (folder / p.name).symlink_to(p)
    (out / "index.csv").write_bytes((texts / "index.csv").read_bytes())


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
