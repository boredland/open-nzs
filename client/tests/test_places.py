import pytest

from kartei import judge, places

ORTSBUCH = """Badendiek
Badendiek Lgm 231 Sta - P über Güſtrow - Epg 8,5 km Kr Fi Ag Güſtrow -
Baden-Baden St 30 000 P Epg
Günters5berge über Gernrode Harz St 973 P Sta - Epg Güntersberge Harz
"""
REGISTER = """Alphabetisches Verzeichnis der Gemeinden

Buckow, Stadt ... 4/29
—//Wendisch .... 4/31
Oken//Wehren- ... 7/11
Olbersleben ...... 17/26
Oldendorf ....... 2/18
— rennen 8/37
"""


@pytest.fixture
def known(tmp_path):
    for name, text in (("o", ORTSBUCH), ("r", REGISTER)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "1.txt").write_text(text)
    places.build(tmp_path / "o", tmp_path / "r", tmp_path / "places.txt")
    return places.Places(tmp_path / "places.txt")


def test_names_from_both_lists(known):
    for name in ("Badendiek", "Güstrow", "Baden-Baden", "Güntersberge", "Gernrode Harz", "Buckow", "Wendisch Buckow",
                 "Wehrenoken", "Olbersleben", "Oldendorf", "Kreis Güstrow", "Buckow a. d. O."):
        assert known.known(name), name
    for name in ("Badendick", "Lgm", "Wehren", "rennen", ""):
        assert not known.known(name), name


def test_chooses_only_between_similar_readings(known):
    def choose(*readings):
        return known.choose("geb_ort", list(readings))

    assert choose("Güstrow", "Güstron", "[unclear]", None) == "Güstrow"
    assert choose("Güstron", "Gustrau") is None  # none is a place
    assert choose("Olbersleben", "Oldendorf") is None  # both are
    assert choose("Güstrow", "Rostok") is None  # another entry, not a misread letter
    # What says more must not lose to the shorter reading.
    for more in ("Güstron 11", "Güstrow II", "Wr.Güstrow", "Güstrow/W"):
        assert choose("Güstrow", more) is None, more
    assert choose("Güstrow I", "Güstrow II") is None
    assert choose("Güstrow", "Güstrow.") is None  # nothing to choose


def test_in_the_comparison(known):
    class Books:
        places = known

        def find(self, readings):
            return []

    def compare(a, b, books=Books()):
        same = {"nachname": "Laschke", "vorname": "Käte", "geb_datum": "1.2.1890", "nsdap_mitgl_nr": "4155814"}
        return judge.compare([1], [("u1", "glm", {"1": {"cards": [same | a]}}), ("u2", "qwen", {"1": {"cards": [same | b]}})], books)[1]["cards"][0]

    town = compare({"wohnort": "Güstrow", "beruf_stand": "Olbersleben"}, {"wohnort": "Güstron", "beruf_stand": "Olbersleden"})
    assert (town["wohnort"]["status"], town["wohnort"]["value"]) == ("supported", "Güstrow")
    assert town["beruf_stand"]["status"] == "disputed"  # places only
    # What readers agree on stays, even if it is not in the list.
    assert compare({"wohnort": "Güstron"}, {"wohnort": "Güstron"})["wohnort"]["status"] == "agreed"


def test_cards_finished_before_the_list_are_decided_when_published(known, tmp_path):
    import json

    from kartei import backup

    field = {"status": "disputed", "value": None, "readings": {"u1": "Güstrow", "u2": "Güstron"}}
    task = "a" * 15
    state = {"finals": [{"reel": "R"}], "users": [], "leases": [], "tasks": [
        {"id": task, "kind": "read", "reel": "R", "status": "done", "frames": "[]", "crops": '[{"frame": 1}]'}]}
    backup.write(tmp_path / "state" / "2026-12-28.json.gz", backup.gzip.compress(json.dumps(state).encode()))
    backup.write(tmp_path / "files" / "compared" / f"{task}-1.json",
                 json.dumps({"frames": {"1": {"agreed": True, "cards": [{"geb_ort": field}]}}}).encode())
    before, after = (backup.cards(tmp_path, set(), p)[0]["fields"]["geb_ort"] for p in (None, known))
    assert (before["status"], before["value"]) == ("disputed", None)
    assert (after["status"], after["value"], len(after["readings"])) == ("supported", "Güstrow", 2)


@pytest.fixture
def dataset(tmp_path):
    """Two folders as tools/rdata_columns.c writes them."""
    rows = [("Klepzig", "Halle-Mers.", "A1")] * 25 + [("Kleptzig", "Halle-Merseburg", "A1")] * 2 + [("Neustadt", "Sachsen", "A1")] * 40 \
        + [("Neusradt", "Sachsen", "A2")] * 30 + [("Neustadt", "Baden", "A1")] * 3 + [("Neusradt", "Baden", "A1")] * 3 + [("\\N", "Baden", "A1"), ("Einmal", "Baden", "A1")]
    for folder, part in (("ok", rows[::2]), ("zk", rows[1::2])):
        (tmp_path / "columns" / folder).mkdir(parents=True)
        (tmp_path / "columns" / folder / "meta").write_text("rows: 1\nnames: file_ID | ortsgr | gau\n")
        for i, column in enumerate((2, 0, 1), 1):
            (tmp_path / "columns" / folder / f"{i:03d}.txt").write_text("".join(r[column] + "\n" for r in part))
    return tmp_path / "columns"


def test_common_ortsgruppen(dataset, tmp_path):
    out = tmp_path / "groups.tsv"
    assert places.build_groups(dataset, out) == {"names": 4, "names with their Gau": 6}
    assert "klepzig\tHalle-Merseburg\t25\n" in out.read_text() and "einmal" not in out.read_text()
    choose = places.Groups(out).choose
    assert choose(["Klepzig", "Kleptzig", None], "Halle-Merseburg") == "Klepzig"
    assert choose(["Klepzig", "Kleptzig"], None) == "Klepzig"  # no Gau read: all of them count
    assert choose(["Klepzig", "Kleptzig"], "Baden") is None  # not seen there
    assert choose(["Neustadt", "Neusradt"], "Sachsen") is None  # both are common
    assert choose(["Neustadt", "Leipzig"], "Sachsen") is None  # another entry, not a misread letter
    assert choose(["Neustadt", "Neustadt 2"], "Sachsen") is None  # says more
    assert choose(["Klepzig", None], "Halle-Merseburg") is None  # nothing to choose
    places.build_groups(dataset, out, without="A2")
    assert places.Groups(out).choose(["Neustadt", "Neusradt"], "Sachsen") == "Neustadt"


def test_both_lists_together(tmp_path):
    (tmp_path / "places.txt").write_text("gustrow\nkleptzig\n")
    (tmp_path / "groups.tsv").write_text("klepzig\tHalle-Merseburg\t90\nbirschen\tSchlesien\t50\n")
    settle = places.Places(tmp_path / "places.txt", tmp_path / "groups.tsv").settle

    def field(name, area, *readings):
        card = {"gau": {"status": "disputed", "value": None, "readings": {"a": area, "b": f"Gau {area}"}},
                name: {"status": "disputed", "value": None, "readings": dict(enumerate(readings))}}
        settle(card)
        return card[name]["value"], card[name].get("evidence", {}).get("kind")

    assert field("ortsgr", "Schlesien", "Birschen", "Pirschen") == ("Birschen", "ortsgruppe")  # with the Gau settled just before
    assert field("ortsgr", "Mecklenburg", "Güstrow", "Güstron") == ("Güstrow", "place")
    assert field("ortsgr", "Halle-Mers.", "Klepzig", "Kleptzig") == (None, None)  # the lists contradict each other
    assert field("wohnort", "Schlesien", "Birschen", "Pirschen") == (None, None)  # Ortsgruppen only


def test_printed_ortsgruppen(tmp_path):
    (tmp_path / "places.txt").write_text("gustrow\nsalitz\n")
    (tmp_path / "groups.tsv").write_text("saltz\tNiederdonau\t50\n")
    (tmp_path / "listed.tsv").write_text("Saitz\tNikolsburg\tNiederdonau\nRohr im Gebirge\tWiener-Neustadt\tNiederdonau\nAm Ruckerlberg\tGraz-Stadt\tSteiermark\nNiemes I\tDeutsch-Gabel\tSudetenland\nAussig III Mitte\tAussig\tSudetenland\n")

    def field(area, *readings, status="disputed", groups=None):
        card = {"gau": {"status": "agreed", "value": area, "readings": {}},
                "ortsgr": {"status": status, "value": readings[0] if status == "agreed" else None, "readings": dict(enumerate(readings))}}
        places.Places(tmp_path / "places.txt", groups, tmp_path / "listed.tsv").settle(card)
        return card["ortsgr"]["status"], card["ortsgr"]["value"]

    assert field("Niederdonau", "Saitz", "Sailz", None) == ("supported", "Saitz")
    assert field("Niederdonau", "Rohr", "Rohn") == ("supported", "Rohr")
    assert field("Steiermark", "Graz", "Gras") == ("supported", "Graz")  # the town of a Kreis
    assert field("Sudetenland", "Niemes", "Niemas") == ("supported", "Niemes")  # one of several there
    assert field("Steiermark", "Saitz", "Sailz")[0] == "disputed"  # another Gau
    assert field("Sachsen", "Saitz", "Sailz")[0] == "disputed"  # not in the list at all
    assert field("Niederdonau", "Saitz", "Salitz") == ("supported", "Saitz")  # though Salitz is a place elsewhere
    assert field("Niederdonau", "Saitz", "Saltz", groups=tmp_path / "groups.tsv")[0] == "disputed"  # contradicts the common ones
    # Agreed, but somebody read a similar name that is in the list.
    assert field("Niederdonau", "Salitz", "Salitz", "Saitz", status="agreed")[0] == "doubtful"
    assert field("Niederdonau", "Salitz", "Salitz", "Salitz", "Saitz", status="agreed")[0] == "agreed"  # three readers
    assert field("Niederdonau", "Salitz", "Salitz", None, status="agreed")[0] == "agreed"  # not being listed says nothing
    assert field("Niederdonau", "Saitz", "Saitz", "Salitz", status="agreed")[0] == "agreed"
    assert field("Niederdonau", "Salitz", "Salitz", "Pottendorf", status="agreed")[0] == "agreed"  # another entry


def test_places_from_wikipedia(tmp_path):
    import gzip

    for name, lines in {
        "geo_tags": ["(1,10,'earth',1,50.1,13.4,1000,'city',NULL,'CZ','42',501,134),", "(2,11,'earth',1,1.0,2.0,1000,'city','a \\'b\\',','US',NULL,10,20),",
                     "(3,12,'earth',1,49.0,11.0,1000,'mountain',NULL,'DE','BY',490,110),", "(4,13,'earth',0,49.0,11.0,1000,'city',NULL,'DE','BY',490,110);"],
        "page": ["(10,0,'Podbo\u0159any',0,0,0.5),", "(11,0,'Podersam_City',0,0,0.5),", "(12,0,'Rauher_Kulm',0,0,0.5),", "(13,0,'Nebenbei',0,0,0.5),",
                 "(20,0,'Podersam',1,0,0.5),", "(23,0,'L\\'Aigle',1,0,0.5),", "(21,1,'Diskussion',1,0,0.5),", "(22,0,'Gro\u00dfer_Berg',1,0,0.5);"],
        "redirect": ["(20,0,'Podbo\u0159any','',''),", "(23,0,'Podbo\u0159any','',''),", "(22,0,'Rauher_Kulm','','');"],
    }.items():
        with gzip.open(tmp_path / f"dewiki-latest-{name}.sql.gz", "wt", encoding="utf-8") as f:
            f.write("INSERT INTO `x` VALUES\n" + "\n".join(lines) + "\n")
    out = tmp_path / "wiki.txt"
    places.build_wiki(tmp_path, out)
    assert {"podersam", "l aigle"} <= set(out.read_text().split("\n"))
    assert not {"podersam city", "rauher kulm", "grosser berg", "nebenbei"} & set(out.read_text().split("\n"))

    (tmp_path / "places.txt").write_text("schreckenstein\n")
    (tmp_path / "groups.tsv").write_text("rosstal\tFranken\t70\nrofstal\tFranken\t30\n")
    out.write_text("podersam\nschneckenstein\nrosstal\naesch\nbonn\nriedersheim\n")
    settle = places.Places(tmp_path / "places.txt", tmp_path / "groups.tsv", None, out).settle

    def field(*readings):
        card = {"geb_ort": {"status": "disputed", "value": None, "readings": dict(enumerate(readings))}}
        settle(card)
        return card["geb_ort"]["value"], card["geb_ort"].get("evidence", {}).get("kind")

    assert field("Fodersam", "Podersam", None) == ("Podersam", "wikipedia")
    assert field("Schreckenstein", "Schneckenstein") == ("Schreckenstein", "place")  # the older lists come first
    assert field("Ro\u00dftal", "R\u00f6fstal") == (None, None)  # a common misreading counts as known
    assert field("Riedersheim", "Rieberstein") == (None, None)  # too different
    assert field("Bonn", "Bonm") == (None, None)  # too short
