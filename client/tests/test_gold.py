import json
import threading
import urllib.error
import urllib.request

import pytest
from kartei import gold

ID = "A3340-MFOK-Z0097-00200"


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "images").mkdir()
    (tmp_path / "images" / f"{ID}.png").write_bytes(b"png")
    gold.write_json(tmp_path / "sample.json", [{"id": ID, "reel": ID[:-6], "frame": 200}])
    return tmp_path


@pytest.fixture
def call(folder):
    server = gold.make_server(folder, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def call(path, body=None, **headers):
        if body is not None:
            headers = {"Content-Type": "application/json", **headers}
            body = json.dumps(body).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_port}{path}", body, headers)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    yield call
    server.shutdown()


def test_save_and_reload(call, folder):
    card = {"nachname": " Zwarg ", "geb_datum": "14.4.02", "evil": "x"}
    assert json.loads(call(f"/api/card/{ID}", {"status": "ok", "cards": [card]})[1]) == {"saved": True}
    got = json.loads(call(f"/api/card/{ID}")[1])["label"]
    assert got["cards"] == [{"nachname": "Zwarg", "geb_datum": "14.4.02"}]
    assert json.loads(call("/api/list")[1]) == [{"id": ID, "done": True}]


def test_blank_second_form_is_ignored(call, folder):
    call(f"/api/card/{ID}", {"status": "ok", "cards": [{"nachname": "Hay"}, {}]})
    assert gold.Store(folder).label(ID)["cards"] == [{"nachname": "Hay"}]


def test_implausible_value_needs_a_second_look(call, folder):
    body = {"status": "ok", "cards": [{"nachname": "A", "geb_datum": "1.1.1931"}]}
    r = json.loads(call(f"/api/card/{ID}", body)[1])
    assert r == {"saved": False, "flags": [{"geb_datum": "under_18_in_1945"}]}
    assert not (folder / "labels" / f"{ID}.json").exists()
    assert json.loads(call(f"/api/card/{ID}", body | {"confirmed": True})[1])["saved"]


def test_rejects_bad_requests(call):
    assert call(f"/api/card/{ID}", {"status": "ok", "cards": [{}]})[0] == 400
    assert call(f"/api/card/{ID}", {"status": "x"})[0] == 400
    assert call(f"/api/card/{ID}", [1])[0] == 400
    assert call(f"/api/card/{ID}", {"status": "no_card"}, **{"Content-Type": "text/plain"})[0] == 400
    assert call("/api/list", Host="evil.example")[0] == 403
    assert call("/image/../sample.json")[0] == 404


def test_no_suggestions_for_main_fields_on_test_cards(call, folder):
    row = {"reel": ID[:-6], "frame": 200, "model": "m", "cards": [
        {"nachname": "Zwang", "vorname": "E", "geb_datum": "1.1.01", "nsdap_mitgl_nr": "1", "gau": "Halle"}]}
    (folder / "readings.jsonl").write_text(json.dumps(row))
    assert json.loads(call(f"/api/card/{ID}")[1])["readings"] == [[{"gau": "Halle"}]]
    call(f"/api/card/{ID}", {"status": "ok", "cards": [{"nachname": "Zwarg"}]})
    label = gold.Store(folder).label(ID)
    assert label["shown"] == [[{"gau": "Halle"}]]
    # A card first checked with all suggestions keeps that record when it is saved again.
    gold.write_json(folder / "labels" / f"{ID}.json", label | {"shown": [[{"nachname": "Zwang"}]]})
    call(f"/api/card/{ID}", {"status": "ok", "cards": [{"nachname": "Zwarg"}]})
    assert gold.Store(folder).label(ID)["shown"] == [[{"nachname": "Zwang"}]]


def test_suggestions_hide_the_model(call, folder):
    (folder / "purpose").write_text("train\n")
    row = {"reel": ID[:-6], "frame": 200, "model": "secret-model", "cards": [{"nachname": "Zwang"}]}
    (folder / "readings.jsonl").write_text(json.dumps(row))
    raw = call(f"/api/card/{ID}")[1]
    assert b"Zwang" in raw and b"secret-model" not in raw


def test_score(folder):
    store = gold.Store(folder)
    store.save(ID, {"status": "ok", "cards": [
        {"nachname": "Zwarg", "vorname": "Erich", "gau": "[unclear]"},
        {"nachname": "Müller", "vorname": "Emil"}]})
    row = {"reel": ID[:-6], "frame": 200, "model": "m", "cards": [
        {"nachname": "Mueller", "vorname": "Emil", "geb_ort": "Jena"},  # order swapped, one invention
        {"nachname": "Zwang", "vorname": "Erich", "gau": "Baden"}]}
    (folder / "readings.jsonl").write_text(json.dumps(row))
    assert gold.score(folder)["m"] == {"nachname": (1, 2), "vorname": (2, 2), "geb_ort": (0, 1)}


def test_training_export_keeps_corrections(folder, tmp_path):
    test = tmp_path / "test"
    test.mkdir()
    gold.write_json(test / "sample.json", [{"id": "x", "reel": "A3340-MFKL-A0001", "frame": 1}])
    (folder / "purpose").write_text("train\n")
    row = {"reel": ID[:-6], "frame": 200, "model": "m", "cards": [{"nachname": "Zwang", "vorname": "Erich"}]}
    (folder / "readings.jsonl").write_text(json.dumps(row))
    gold.Store(folder).save(ID, {"status": "ok", "cards": [{"nachname": "Zwarg", "vorname": "Erich"}]})
    counts = gold.export_training([folder], test, tmp_path / "out")
    assert counts["train"] + counts["validation"] == 1 and counts["corrected_fields"] == 1
    line = json.loads("".join(p.read_text() for p in (tmp_path / "out").glob("*.jsonl")))
    assert line["answer"] == {"cards": [{"nachname": "Zwarg", "vorname": "Erich"}]}
    assert line["corrections"] == [{"card": 0, "field": "nachname", "model": "Zwang", "human": "Zwarg"}]


def test_test_cards_are_never_exported(folder, tmp_path):
    with pytest.raises(SystemExit, match="test cards"):  # no marker counts as test
        gold.export_training([folder], folder, tmp_path / "out")
    (folder / "purpose").write_text("train\n")
    with pytest.raises(SystemExit, match="both folders"):
        gold.export_training([folder], folder, tmp_path / "out")
    with pytest.raises(SystemExit, match="--avoid"):
        gold.sample(tmp_path / "new", tmp_path / "none.csv", 4, kind="train")
