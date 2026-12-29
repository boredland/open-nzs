from kartei import books, judge, phone

REGISTER = ["Ortsregister: Nassau — Neheim"] + ["Nauen (Mark) . . . . 5", "Nauendorf (Saalkreis) . . 6", "Naugard . . . . 7",
            "Naujeningken . . . 8", "Löbejün s. Nauendorf.", "Plötz s. Nauendorf.", "Domnitz s. Nauendorf.",
            "Wieskau s. Nauendorf.", "Farbezin s. Naugard.", "Glewitz s. Naugard.", "Zickerke s. Naugard."] + ["Xdorf s. Nauen."] * 50
PAGE = ["6 (Band III) Nauen: Voigt — Naujeningken: Kreissparkasse",
        "616 Voigt, Wilh., Töpfermstr., Hamburgerstr. 30", "646 Vollenscheer, Erich, Radio, Baderstr. 12",
        "421. 422 Zuckerfabrik.", "236 Zumbach, Rich., Schlächter, Holzm.Str. 22",
        "Nauendorf (Saalkreis) W. 8-20.", "251 Ackermann, Karl, Gärtnerei, Löbejün", "215 Amtsgericht Löbejün",
        "258 Beckmann, Karl, Pfarrer, Domnitz", "384 Böhme, Karl, Landwirt, Plötz", "342 Böttcher, Richard, Bauer"]
UNREADABLE = ["TTrcp'hlrsni W. 8-20.", "3 Adam, Paul, Bauer, Farbezin", "4 Beier, Max, Bauer, Glewitz",
              "5 Conrad, Otto, Schmied, Zickerke", "6 Dahl, Fritz, Lehrer"]


def volume(*pages):
    return [(n, p) for n, p in enumerate(pages, 1)]


def found(*pages):
    names, villages, _ = phone.register([volume(REGISTER)])
    return {(town, name) for town, _, name, _ in phone.entries(volume(*pages), phone.Towns(names), villages)}


def test_people_get_the_town_of_their_heading_or_the_village_at_the_end():
    got = found(PAGE)
    assert {("nauen", "Voigt"), ("nauen", "Zumbach"), ("nauendorf", "Böttcher")} <= got
    assert {("lobejun", "Ackermann"), ("domnitz", "Beckmann"), ("plotz", "Böhme")} <= got
    assert len(got) == 7  # no offices, no firms


def test_villages_name_the_town_of_an_unreadable_heading():
    assert ("naugard", "Dahl") in found(PAGE + UNREADABLE)


def test_nobody_gets_a_town_after_an_unreadable_heading_without_villages():
    lost = [x.split(", F")[0].replace("Farbezin", "").replace("Glewitz", "").replace("Zickerke", "") for x in UNREADABLE]
    assert not {name for _, name in found(PAGE + lost)} & {"Adam", "Beier", "Conrad", "Dahl"}


def test_register_adverts_and_trades_give_nothing():
    assert not found(["4193. Tiefbau — 4306. Tuchfabriken(Band III) 299", "26 55 Behm, Werner, Tiefbau, Papenstr. 129"])


def test_phone_book_and_private_book_in_the_file(tmp_path):
    public, private = tmp_path / "public", tmp_path / "private"
    text = "\n\n".join(f"=== page {n} ===\n" + "\n".join(p) for n, p in volume(REGISTER, PAGE))
    for folder, title, content in ((public, "Deutsches Reich/Reichstelefonbuch 1938/Band 3", text),
                                   (private, "Musterstadt/Adressbuch 1938", "=== page 1 ===\nZwarg, Erich, Maler, Friedrichstr. 25\n")):
        folder.mkdir()
        (folder / "index.csv").write_text(f"file,title,year,source\na.txt,{title},1938,x\n")
        (folder / "a.txt").write_text(content)
    books.build(public, tmp_path / "b.sqlite", workers=1, private=private)
    b = books.Books(tmp_path / "b.sqlite")

    # First name and street are abbreviated in the phone book
    card = {"nachname": "Zumbach", "vorname": "Richard", "wohnort": "Nauen", "strasse": "Holzmarktstr.", "hausnummer": "22"}
    hit, = b.find([card])
    assert (hit["kind"], hit["book"]) == ("address", "Deutsches Reich/Reichstelefonbuch 1938/Band 3: Nauen")
    assert not b.find([card | {"vorname": "Paul"}])
    assert b.find([card | {"hausnummer": "9"}])[0]["kind"] == "street"

    # The judge sends its results to the server: a private book may be named there, its lines not
    card = {"nachname": "Zwarg", "vorname": "Erich", "wohnort": "Musterstadt", "strasse": "Friedrichstr.", "hausnummer": "25"}
    readings = [("a", "x", {"1": {"cards": [card]}}), ("b", "y", {"1": {"cards": [card | {"nachname": "Zwang"}]}})]
    name = judge.compare([1], readings, b)[1]["cards"][0]["nachname"]
    assert (name["status"], name["value"]) == ("supported", "Zwarg")
    assert name["evidence"]["book"] == "Musterstadt/Adressbuch 1938" and "entry" not in name["evidence"]
    assert "Maler" not in str(name)
