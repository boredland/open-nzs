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


@pytest.fixture
def known(tmp_path):
    for name, rows in (("nrw", NRW), ("bw", BW)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "00000.json.gz").write_bytes(gzip.compress(json.dumps(rows).encode()))
        (tmp_path / name / "cursor.json").write_text('{"done": true}')
    count = files.build(tmp_path, tmp_path / "f.sqlite")
    assert (count["nrw entries"], count["nrw people"], count["bw people"]) == (4, 3, 2)
    return files.Files(tmp_path / "f.sqlite")


def card(last="Großbach", first="Karl", born="23.9.04", status="agreed"):
    return {f: {"status": status, "value": v} for f, v in (("nachname", last), ("vorname", first), ("geb_datum", born))}


def numbers(found):
    return [int(f["id"]) for f in found]


def test_name_and_whole_birth_date_must_fit(known):
    assert known.find(card())[0] == {"id": f"{1:032d}", "archive": "nrw", "scan": True}
    assert numbers(known.find(card())) == [1, 5]  # scans first
    assert numbers(known.find(card(first="Anna Maria"))) == [3]
    for other in (card(last="Schulz"), card(first="Emil"), card(born="23.9.05"), card(born="1904"), card(born="9.1904"),
                  card(status="disputed"), {}):
        assert known.find(other) == []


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
    assert numbers(row["files"]) == [1, 5]
    assert numbers(backup.found(1, 1, row["fields"], row["files"])["files"]) == [1, 5]
    (tmp_path / "gold").mkdir()
    (tmp_path / "gold" / "sample.json").write_text("[]")
    text = backup.export(tmp_path, tmp_path / "gold", None, known)["cards.csv"].decode("utf-8-sig")
    assert text.splitlines()[1].endswith(f"/item/{1:032d} {backup.ITEM}{5:032d}")
