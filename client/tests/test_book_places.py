import csv
import runpy
from pathlib import Path

tool = runpy.run_path(str(Path(__file__).parents[2] / "tools" / "address_book_places.py"))


def test_books_are_listed_by_place_with_links_to_every_part(tmp_path):
    (tmp_path / "a").mkdir()
    for name in ("Köln 1.txt", "Köln 1.part2.txt", "Köln 1.part10.txt", "late.txt", "aachen.txt"):
        (tmp_path / "a" / name).write_text("x")
    with (tmp_path / "index.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "title", "year", "characters", "text", "note", "source"])
        for file, title, year in (("late.txt", "Köln/Adressbuch 1950", 1950), ("Köln 1.txt", "Köln/Adressbuch 1937", 1937),
                                  ("aachen.txt", "Aachen/Adressbuch 1920", 1920), ("gone.txt", "Bonn/Adressbuch 1938", 1938)):
            w.writerow([f"a/{file}", title, year, 5, "tesseract", "", "https://example.org"])
    rows = tool["rows"](tmp_path)
    assert [(r["place"], r["year"]) for r in rows] == [("Aachen", "1920"), ("Köln", "1937"), ("Köln", "1950")]
    links = rows[1]["text"].split(" ")
    assert [x.rsplit("/", 1)[1] for x in links] == ["K%C3%B6ln%201.txt", "K%C3%B6ln%201.part2.txt", "K%C3%B6ln%201.part10.txt"]
    assert all(x.startswith("https://raw.githubusercontent.com/boredland/open-nzs/refs/heads/address-books/a/") for x in links)
