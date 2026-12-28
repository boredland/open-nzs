import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "tools"))
import address_book_places as tool  # noqa: E402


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
    rows = tool.rows(tmp_path)
    assert [(r["place"], r["year"]) for r in rows] == [("Aachen", "1920"), ("Köln", "1937"), ("Köln", "1950")]
    links = rows[1]["text"].split(" ")
    assert [x.rsplit("/", 1)[1] for x in links] == ["K%C3%B6ln%201.txt", "K%C3%B6ln%201.part2.txt", "K%C3%B6ln%201.part10.txt"]
    assert all(x.startswith("https://raw.githubusercontent.com/boredland/open-nzs/refs/heads/address-books/a/") for x in links)


VILLAGES = """Müller, Karl, Schlosser, Hauptstr. 3
Contwig
Bürgermeister: Karl Klein
Einwohnerzahl: 2954
Schmidt, Anna, Hauptstr. 5
Gemeinde Dellfeld bei Zweibrücken
640 Einw., Post am Ort
Schulen
Bürgermeister und Gemeinde
Müller
Einwohnerzahl
Müller, Paul
Müller, Hans
Müller, Otto
Müller, Emil
Müller, Franz
Müller, Georg
Müller, Max
Stambach
"""


def test_villages_with_their_own_part_are_found(tmp_path):
    book = tmp_path / "b.txt"
    book.write_text(VILLAGES)
    names = {tool.plain(n): n for n in ("Contwig", "Dellfeld", "Stambach", "Müller", "Ulm")}
    assert tool.villages([book], names) == ["Contwig", "Dellfeld"]
    book.write_text("Contwig\nBürgermeister: Karl Klein\nEinwohnerzahl: 5\n")
    assert tool.villages([book], names) == []  # a single one is mostly chance


def test_villages_found_before_are_kept(tmp_path):
    (tmp_path / "b.txt").write_text(VILLAGES)
    (tmp_path / "index.csv").write_text("file,title,year,characters,text,note,source\nb.txt,Zweibrücken/Adressbuch 1932,1932,5,tesseract,,x\n")
    names = ["Contwig", "Dellfeld", "Schulen", "Zweibrücken"]
    [row] = tool.rows(tmp_path, names)
    assert row["villages"] == "Contwig; Dellfeld"
    with (tmp_path / "places.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, tool.FIELDS)
        w.writeheader()
        w.writerow(row | {"villages": "Contwig"})
    assert tool.rows(tmp_path)[0]["villages"] == "Contwig"
