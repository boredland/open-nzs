import gzip
import json
import sqlite3
from pathlib import Path

import pytest

from kartei import backup, files, lists


def entry(i, label, *view, scan=False):
    return {"id": f"{i:032d}", "label": [label], "view": list(view)} | ({"digitalisat": "true"} if scan else {})


NRW = [entry(1, "Entnazifizierung Karl Grossbach , geb. 23.09.1904 (Prokurist)", scan=True),
       entry(2, "Entnazifizierung Karl Grossbach , geb. 24.09.1904 (Prokurist)"),
       entry(3, "Entnazifizierung Anna Grossbach , geb. 23.09.1904"),
       entry(4, "Entnazifizierungsausschuss Remscheid, Allgemeines")]
BW = [entry(5, "Großbach, Carl Heinrich", "Spruchkammerakten", "Wohnort: Ulm   Geburtsdatum: 23.09.1904"),
      entry(6, "Fornsbach - Großerlach", "Archivale"),
      entry(7, "Klein, Karl", "Geburtsdatum: 23.09.1904")]
SH = [entry(8, "Fragebögen A - G", "Enthält: Fragebögen von: Grossbach, Karl (geb. 23.09.1904) Klein, Anna Maria (geb. 01.02.1890)"),
      entry(9, "Grossbach, Karl", "Enthält: geb. 01.03.1890, Geschäftszeichen: I/726"),
      entry(10, "Beschwerden", "Angaben zur Person (1): Personenname: Klein, Karl\nAngaben zur Person (1): Geburtsdatum: 02.03.1891")]
BB = [entry(11, "Einzelfälle G", "Rep. 203 Entnazifizierungskommission", "Enthält: Grosbach (Großbach), Karl, *23.09.1904. - Klein geb. Muster, Dr. Anna, *5.6.1895."),
      entry(12, "Grossbach, Karl, *23.09.1904", "Polizei (außerhalb Entnazifizierung)")]
BE = [entry(13, "Entnazifizierungsverfahren Anna Klein geb. Muster (*17.01.1910)"),
      entry(14, "Entnazifizierungsverfahren I/1-2", "Enthält: Vorgang Nr. 1 Karl von Klein (*18.01.1910).- Nr. 2/IX Karl Muster (*19.01.1910)")]
RKK = [entry(15, "ohne Titel", "BArch R 9361-V/1", "Großbach, Karl Geburtsdatum: 23.9.1904"), entry(16, "ohne Titel", "Klein, Karl Geburtsdatum: 1881")]
ALL = {"nrw": NRW, "bw": BW, "sh": SH, "bb": BB, "be": BE, "rkk": RKK}


@pytest.fixture
def known(tmp_path):
    for name, rows in ALL.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "00000.json.gz").write_bytes(gzip.compress(json.dumps(rows).encode()))
        (tmp_path / name / "cursor.json").write_text('{"done": true}')
    count = files.build(tmp_path, tmp_path / "f.sqlite")
    assert count["nrw entries"] == 4 and [count[f"{a} people"] for a in ALL] == [3, 2, 4, 2, 3, 1]
    return files.Files(tmp_path / "f.sqlite")


def card(last="Großbach", first="Karl", born="23.9.04", status="agreed"):
    return {f: {"status": status, "value": v} for f, v in (("nachname", last), ("vorname", first), ("geb_datum", born))}


def numbers(found):
    return [int(f["id"]) for f in found]


def test_name_and_whole_birth_date_must_fit(known):
    assert known.find(card())[0] == {"id": f"{1:032d}", "archive": "nrw", "scan": True, "several": False}
    assert numbers(known.find(card())) == [1, 5, 8, 11, 15]  # scans first, Reichskulturkammer last
    assert numbers(known.find(card(first="Anna Maria"))) == [3]
    for other in (card(last="Schulz"), card(first="Emil"), card(born="23.9.05"), card(born="1904"), card(born="9.1904"),
                  card(status="disputed"), {}):
        assert known.find(other) == []


def test_people_of_every_archive(known):
    assert [f["several"] for f in known.find(card())] == [False, False, True, True, False]
    for i, last, first, born in ((8, "Klein", "Anna", "1.2.90"), (9, "Großbach", "Karl", "1.3.90"), (10, "Klein", "Karl", "2.3.91"),
                                 (11, "Klein", "Anna", "5.6.95"), (13, "Klein", "Anna", "17.1.10"), (14, "von Klein", "Karl", "18.1.10"),
                                 (14, "Muster", "Karl", "19.1.10")):
        assert numbers(known.find(card(last, first, born))) == [i]


def test_long_lists_are_read_quickly():
    words = "Enthält: Entnazifizierung " + "Karl Heinrich Beispiel " * 2000
    for archive in files.ARCHIVES:
        assert files.people(archive, words, [words]) == []


def test_an_incomplete_list_is_refused(tmp_path):
    (tmp_path / "nrw").mkdir()
    (tmp_path / "nrw" / "cursor.json").write_text('{"done": false}')
    with pytest.raises(SystemExit, match="not fetched completely"):
        files.build(tmp_path, tmp_path / "f.sqlite")


def test_links_are_published(known, tmp_path):
    task = "a" * 15
    state = {"finals": [{"reel": "A3340-MFOK-T0001"}], "users": [], "leases": [], "tasks": [
        {"id": task, "kind": "read", "reel": "A3340-MFOK-T0001", "status": "done", "frames": "[]", "crops": '[{"frame": 1}]'}]}
    backup.write(tmp_path / "state" / "2026-12-28.json.gz", gzip.compress(json.dumps(state).encode()))
    fields = {f: c | {"readings": {}} for f, c in card().items()}
    backup.write(tmp_path / "files" / "compared" / f"{task}-1.json",
                 json.dumps({"frames": {"1": {"agreed": True, "cards": [fields]}}}).encode())
    [row] = backup.cards(tmp_path, set(), None, known)
    assert numbers(row["files"]) == [1, 5, 8, 11, 15]
    assert numbers(backup.found(1, 1, row["fields"], row["files"])["files"]) == [1, 5, 8, 11, 15]
    (tmp_path / "gold").mkdir()
    (tmp_path / "gold" / "sample.json").write_text("[]")
    text = backup.export(tmp_path, tmp_path / "gold", None, known)["cards.csv"].decode("utf-8-sig")
    assert " ".join(f"{backup.ITEM}{i:032d}" for i in (1, 5, 8, 11)) + f",{backup.ITEM}{15:032d}," in text.splitlines()[1]


GUID = "17312594-a780-43ea-bd55-1adf23b9f65e"
BODY = ("<div class='titel'>x</div><div class='table' ><div class='tr'><div class='newtd header'>Betroffene(r)</div><div class='newtd header'>Geburtsdatum</div>"
        "<div class='newtd header'>Wohnorte</div></div><div class='tr'><div class='newtd'>Gro&szlig;bach, Karl, Dr.</div><div class='newtd'>1904-09-23</div>"
        "<div class='newtd'>Ulm</div></div><div class='tr'><div class='newtd'>Klein, Anna</div><div class='newtd'>1890</div></div></div>")
SAAR = """<Datenbank><Objekt><Signatur_x058x_>StKpolS 7</Signatur_x058x_><Titel>Großbach, Karl, geb. 23. Sept. 1904 in Ulm, und Ehefrau Großbach, Anna,
geb. Klein, geboren 1. Febr. 1910</Titel><Personen>Großbach, Karl; Großbach, Anna; Klein, Anna</Personen></Objekt></Datenbank>"""


def add_list(folder, source, sql, rows, done=True):
    folder.mkdir(parents=True)
    (folder / "source.json").write_text(json.dumps(source))
    db = sqlite3.connect(folder / "list.sqlite")
    db.executescript(sql + "; CREATE TABLE state (done TEXT)")
    for table, row in rows:
        db.execute(f"INSERT INTO {table} VALUES ({','.join('?' * len(row))})", row)
    if done:
        db.execute("INSERT INTO state VALUES ('2027-01-03')")
    db.commit()
    db.close()


@pytest.fixture
def more(known, tmp_path):
    arcinsys = "CREATE TABLE rows (id TEXT, sig TEXT, title TEXT, fields TEXT); CREATE TABLE details (id TEXT, text TEXT)"
    source = {"system": "arcinsys", "host": "arcinsys.example.de", "archive": "Archiv"}
    add_list(tmp_path / "lists" / "a", source, arcinsys, [
        ("rows", ("v1", "HHStAW, 520/01, 19", "Großbach, Karl", '{"Personenname": "Großbach, Karl", "Geburtsdatum": "1904-09-23"}')),
        ("rows", ("v2", "StAB, 4.66 - I., 2", "Abel - Klein", '{"Enthält": "Abel, Emil, geb. 9.4.1900; Großb..."}')),
        ("details", ("v2", "StAB Titel Titel Abel - Klein Enthält Enthält Abel, Emil, geb. 09.04.1900, Maler; Großbach, Karl, geb. 23.09.1904."))])
    add_list(tmp_path / "lists" / "b", source, arcinsys, [("rows", ("v3", "X 1", "Großbach, Karl, geb. 23.09.1904", "{}"))], done=False)
    add_list(tmp_path / "lists" / "c", {"system": "apertus", "holding": "R 18", "archive": "Landesarchiv"},
             "CREATE TABLE files (id TEXT, sig TEXT, body TEXT)", [("files", (GUID, "Nr. 5", BODY)), ("files", ("x", "Nr. 6", "wrong"))])
    (tmp_path / "lists" / "d").mkdir()
    (tmp_path / "lists" / "d" / "source.json").write_text('{"system": "saarland", "archive": "Landesarchiv des Saarlandes"}')
    (tmp_path / "lists" / "d" / "x.xml").write_text(SAAR)
    count = files.build(tmp_path, tmp_path / "f.sqlite")
    assert [count[f"{x} people"] for x in "acd"] == [3, 1, 2] and count["b (incomplete, left out)"] == 0
    return files.Files(tmp_path / "f.sqlite")


def test_lists_of_other_archives(more):
    assert len(more.find(card())) == files.MOST
    rows = more.db.execute("SELECT surname, first, born, ref, url, archive, people FROM files WHERE ref IS NOT NULL").fetchall()
    assert ("Abel", "Emil", "1900-04-09", "StAB, 4.66 - I., 2", "https://arcinsys.example.de/arcinsys/detailAction?detailid=v2", "Staatsarchiv Bremen", 2) in rows
    assert ("Großbach", "Karl", "1904-09-23", "R 18, Nr. 5", f"https://apertus.rlp.de/index.php?PLINK=1&ID={GUID}", "Landesarchiv", 1) in rows
    [anna] = more.find(card(first="Anna", born="1.2.1910"))
    assert anna == {"ref": "StKpolS 7", "archive": "Landesarchiv des Saarlandes", "scan": False, "several": True}
    [emil] = more.find(card("Abel", "Emil", "9.4.1900"))
    assert emil["url"].endswith("=v2") and "id" not in emil and emil["several"]


def test_an_older_index_still_works(known, tmp_path):
    db = sqlite3.connect(tmp_path / "f.sqlite")
    db.executescript("ALTER TABLE files DROP COLUMN ref; ALTER TABLE files DROP COLUMN url")
    db.close()
    assert numbers(files.Files(tmp_path / "f.sqlite").find(card())) == [1, 5, 8, 11, 15]


@pytest.mark.parametrize(("title", "fields", "full", "who"), [
    ("Name, Vorname, Titel: Beck, Johann von der Geburtsdatum: 30.05.1880...", {"Geburtsdatum": "1880", "Personenname": "Beck, Johann"}, None, [("Beck", "Johann von der", "30.05.1880")]),
    ("Name, Vorname, Titel: Lang, Ida (geb. Kurz) Geburtsdatum:...", {}, "Titel Titel Name, Vorname, Titel: Lang, Ida (geb. Kurz) Geburtsdatum: 1.2.1900 Wohnort", [("Lang", "Ida", "1.2.1900")]),
    ("Name, Vorname, Titel: Lang, Ida Geburtsdatum: Wohnort, Kreis:...", {}, None, []),
    ("Namenskartei", {"Personenname": "Jüngste Person (geschätzt)", "Geburtsdatum": "1927"}, None, []),
    ("Aa, Heinrich von der, geb. 13.07.1901", {}, None, [("Aa", "Heinrich von der", "13.07.1901")]),
    ("Überlandwerk AG, ohne Geburtsdatum", {}, None, [])])
def test_entries_of_arcinsys(title, fields, full, who):
    assert lists.arcinsys(title, fields, full) == who


def test_long_entries_are_read_quickly():
    words = "Name, Vorname, Titel: " + "Karl Heinrich, Beispiel, " * 4000
    assert lists.arcinsys(words, {"Enthält": words}, None) == lists.saarland(words, ["Karl Heinrich, Beispiel"], "") == []


def test_signatures_without_an_address_have_their_own_column(tmp_path, monkeypatch):
    (tmp_path / "sample.json").write_text("[]")
    row = {"reel": "A3340-MFOK-T0001", "frame": 1, "card": 1, "fields": {}, "files": [
        {"ref": "StKpolS 7", "archive": "Landesarchiv", "scan": False}, {"ref": "R 18", "url": "https://a/b", "archive": "Archiv", "scan": False}]}
    monkeypatch.setattr(backup, "cards", lambda *a: [row])
    head, line = backup.export(tmp_path, tmp_path)["cards.csv"].decode("utf-8-sig").splitlines()
    assert "denazification_files,reichskulturkammer_files,denazification_files_offline," in head and ',https://a/b,,"Landesarchiv, StKpolS 7",' in line


def test_apertus_list_ends_as_complete(tmp_path):
    """Everything is fetched already, so the tool sends nothing and only marks the end."""
    import sqlite3
    import subprocess
    import sys
    tool = Path(__file__).parents[2] / "tools/fetch_apertus.py"
    db = sqlite3.connect(tmp_path / "list.sqlite")
    db.executescript("""create table klass(id text, start int, done int default 0, primary key(id,start)); insert into klass values('',0,1);
        create table files(id text primary key, klass text, sig text, title text, body text); insert into files values('x','','Nr. 1','t','b');""")
    db.close()
    (tmp_path / "source.json").write_text('{"system": "apertus"}')
    assert not lists.complete(tmp_path)
    subprocess.run([sys.executable, tool, "R 18", "", tmp_path], check=True, timeout=60)
    assert lists.complete(tmp_path)
