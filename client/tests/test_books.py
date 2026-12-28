import csv

import pytest

from kartei import books, gold, judge

TEXT = """=== page 7 ===
Plafchke, Bruno, Buchhalt., Hauptstr. 3
— Käte, vw. Major, Friedenau, Schwalbacher Str. 5 T.
Messner, Alexander, Telefonmont., Siemensst., Rohrdamm 32 b
Schulz, Karl, Friedrichstr. 8
=== page 8 ===
Friedrich, Paul, Schlosser, Rüdersdorfer Str. 49
"""


@pytest.fixture
def found(tmp_path):
    (tmp_path / "b.txt").write_text(TEXT + "".join(f"Müller, Hans, Arb., Ahornstr. {n}\n" for n in range(1, 40)))
    with (tmp_path / "index.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, ["file", "title", "year", "source"])
        w.writeheader()
        w.writerow({"file": "b.txt", "title": "Berlin/Adressbuch 1937", "year": 1937, "source": "https://example.org/b"})
        w.writerow({"file": "gone.txt", "title": "Berlin/Adressbuch 1910", "year": 1910, "source": ""})
    assert books.build(tmp_path, tmp_path / "b.sqlite", workers=1)["books"] == 1
    return books.Books(tmp_path / "b.sqlite")


def card(nachname, vorname, strasse, **more):
    return {"nachname": nachname, "vorname": vorname, "strasse": strasse, "ortsgr": "Berlin", "geb_datum": "1.2.1890",
            "nsdap_mitgl_nr": "4155814"} | more


def compare(a, b, found):
    return judge.compare([1], [("u1", "glm", {"1": {"cards": [a]}}), ("u2", "qwen", {"1": {"cards": [b]}})], found)[1]


def test_book_decides_between_two_read_surnames(found):
    # The book's own text has f for the long s, and only one reader got the street.
    a, b = card("Laschke", "Käte", ""), card("Plaschke", "Käte", "B. Schwalbacherstr. 5/3")
    out = compare(a, b, found)
    name = out["cards"][0]["nachname"]
    assert out["agreed"] and name["status"] == "supported" and name["value"] == "Plaschke"
    assert (name["evidence"]["year"], name["evidence"]["page"]) == (1937, 7)
    assert not compare(a, b, None)["agreed"]
    # Other disputed main fields still need another reader.
    assert not compare(a, b | {"geb_datum": "7.2.1890"}, found)["agreed"]


def test_a_name_nobody_read_is_only_a_hint(found):
    out = compare(card("Meißner", "Alexander", "Rohrdamm 32"), card("Heßner", "Alexander", "Rohrdamm 32"), found)
    name = out["cards"][0]["nachname"]
    assert not out["agreed"] and name["status"] == "disputed" and name["hints"][0]["surname"] == "Messner"


def test_weak_matches_do_not_decide(found):
    other_house = compare(card("Laschke", "Käte", "Schwalbacherstr. 9"), card("Plaschke", "Käte", "Schwalbacherstr. 9"), found)
    assert other_house["cards"][0]["nachname"]["status"] == "disputed"
    common = compare(card("Müller", "Hans", "Ahornstr. 9"), card("Möller", "Hans", "Ahornstr. 9"), found)
    assert common["cards"][0]["nachname"]["status"] == "disputed"
    assert common["cards"][0]["nachname"]["hints"][0]["common"]
    # A first name inside a street name is not a first name; another town is no match.
    assert not found.find([card("Schulz", "Friedrich", "Friedrichstr. 8")])
    assert not found.find([card("Plaschke", "Käte", "Schwalbacherstr. 5", ortsgr="Kiel")])


def test_names_a_book_cannot_tell_apart_stay_disputed():
    hit = {"kind": "address", "surname": "Kesler", "common": False}
    assert books.backed(["Kefler", "Kesler"], [hit]) is None
    assert books.backed(["Kesler", "Kegler"], [hit])[0] == "Kesler"
    assert books.backed(["Kesler", "Kegler"], [hit, hit | {"surname": "Kegler"}]) is None
    assert books.backed(["Kesler", "Kegler"], [hit, hit | {"surname": "Keslcr"}])[0] == "Kesler"  # misread in another year


def test_hints_are_shown_for_training_cards_only(tmp_path, found):
    for kind, n in (("train", 1), ("test", 0)):
        folder = tmp_path / kind
        folder.mkdir()
        (folder / "purpose").write_text(kind)
        gold.write_json(folder / "sample.json", [{"id": "R-00001", "reel": "R", "frame": 1}])
        (folder / "readings.jsonl").write_text(
            '{"reel": "R", "frame": 1, "cards": [{"nachname": "Plaschke", "vorname": "Käte", '
            '"strasse": "Schwalbacherstr. 5", "ortsgr": "Berlin"}]}\n')
        assert len(gold.book_hints(gold.Store(folder), "R-00001", found)) == n


def test_judge_closes_a_group_with_the_help_of_a_book(found, capsys):
    a, b = card("Laschke", "Käte", ""), card("Plaschke", "Käte", "Schwalbacherstr. 5")
    data = {x: {"work": [{"task": "t1", "id": x, "reel": "R"}], "data": {"results": {x: {"1": {"cards": [c]}}}}}
            for x, c in (("l1", a), ("l2", b))}
    sent = {}

    def api(path, body=None):
        if path == "/admin/pending":
            return []
        if path == "/admin/names/R":
            return []
        if path == "/admin/finished":
            return []
        if path == "/admin/ready":
            return [{"id": "t1", "reel": "R", "final": 0, "frames": [{"frame": 1}], "leases": [
                {"lease": "l1", "user": "u1", "family": "glm"}, {"lease": "l2", "user": "u2", "family": "qwen"}]}]
        if path.startswith("/admin/submission/"):
            return data[path.rsplit("/", 1)[1]]
        sent[path] = body
        return {"status": "done"}

    judge.run_once(api, None, found)
    assert sent["/admin/settle/t1"]["open"] == []
    assert "1 surnames settled by film order or address books" in capsys.readouterr().out


def test_towns_match_with_and_without_additions():
    assert books.place("Frankfurt am Main/Adressbuch 1938") == "frankfurt"
    assert books.place("Lüneburg und Landkreis Lüneburg/Adressbuch 1930") == "luneburg"
    assert books.place("Kreis Moers/Adressbuch 1938") == "moers"
    assert books.place("Landkreis Grafschaft Hoya/Adressbuch 1936") == "hoya"
    assert books.place("Kreischa/Adressbuch 1936") == "kreischa"
    known = {"frankfurt", "koln", "halle", "mulheim", "berlin"}
    for written, town in (("Frankfurt a.M.", "frankfurt"), ("Frankfurt-M.", "frankfurt"), ("Köln-Mülheim", "koln"),
                          ("Halle a. S.", "halle"), ("Mülheim-Ruhr", "mulheim"), ("Bln. N 4", "berlin")):
        assert books.known_place(written, known) == town
    for other in ("Hallein", "Kölnmauen", "Bad Halle", ""):
        assert books.known_place(other, known) is None


def test_surnames_survive_address_lines_and_lost_dashes():
    text = """=== page 3 ===
Stein, Paul, Maurer, Hauptstr. 4
Steuer Heinrich, Bahngehilfe, Hauptstr. 5
SEtrassel Alois, Feldhüter, Hauptstr. 221
— Bernhard, Fabrikarb., Pirmasenser
Straße 95
— Emil, Schmied, Bergstr. 1
Jakob, Maurer, Hauptstr. 221
— Percy, Obsthändler, Jahnstr. 2
| Teuscher Friedrich, Ackerer, Bahnhofstr. 67
Straße 12
Thiele Kaufm., Flurstr. 7
Karl, Schlosser, Flurstr. 9
Thoma, Anna, Flurstr. 11
"""
    assert [(name, rest.split(",")[0].split()[0]) for _, name, rest in books.entries(text)] == [
        ("Stein", "Paul"), ("Steuer", "Heinrich"), ("SEtrassel", "Alois"), ("SEtrassel", "Bernhard"), ("SEtrassel", "Emil"),
        ("SEtrassel", "Jakob"), ("SEtrassel", "Percy"), ("Teuscher", "Friedrich"), ("Thiele", "Kaufm."), ("Thiele", "Karl"), ("Thoma", "Anna")]


def test_first_names_come_from_the_books():
    assert "percy" in books.first_names([{"percy"}] * books.MANY) and "percy" not in books.first_names([{"percy"}])
