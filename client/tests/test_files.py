import gzip
import json

import pytest

from kartei import backup, files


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
    assert text.splitlines()[1].endswith(" ".join(f"{backup.ITEM}{i:032d}" for i in (1, 5, 8, 11)) + f",{backup.ITEM}{15:032d}")
