import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "tools"))
import address_book_text as books  # noqa: E402


def row(name):
    return dict.fromkeys(books.FIELDS, "") | {"file": name}


def test_two_programs_do_not_overwrite_each_others_books(tmp_path):
    out = tmp_path / "texts"
    out.mkdir()
    books.save_index(out / "index.csv", row("a.txt"))
    stale = books.load_index(out / "index.csv")
    books.save_index(out / "index.csv", row("b.txt"))  # by another program
    assert set(books.save_index(out / "index.csv", stale["a.txt"])) == {"a.txt", "b.txt"}
    assert {p.name for p in out.iterdir()} == {"index.csv"}  # locks lie outside: the folder is published


def test_a_book_is_read_by_one_card_only(tmp_path):
    out = tmp_path / "texts"
    out.mkdir()
    mine = books.locked(out, "site/book.txt", wait=False)
    assert mine and books.locked(out, "site/book.txt", wait=False) is None
    assert books.locked(out, "site/other.txt", wait=False)
    mine.close()
    assert books.locked(out, "site/book.txt", wait=False)
