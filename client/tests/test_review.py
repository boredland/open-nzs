import json
import threading
import urllib.error
import urllib.request

import cv2
import numpy as np
import pytest

from kartei import review

REEL = "A3340-MFOK-Z0001"
ID = f"{REEL}-00010"
A = {"nachname": "Zwarg", "vorname": "Erich", "geb_datum": "14.4.02", "nsdap_mitgl_nr": "2679094"}


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "png").mkdir()
    (tmp_path / "gold").mkdir()
    (tmp_path / "gold" / "sample.json").write_text(json.dumps([{"id": "x", "reel": "A3340-MFOK-Z0002", "frame": 1}]))
    page = np.full((1600, 1000), 255, np.uint8)
    page[900:1500, 150:500:3] = 0
    for n in (10, 11):
        cv2.imwrite(str(tmp_path / "png" / f"{REEL}-{n:05d}.png"), page)
    rows = [{"reel": REEL, "frame": n, "family": fam, "cards": [A | ({"vorname": first} if n == 10 else {})]}
            for n in (10, 11) for fam, first in (("glm", "Erich"), ("qwen", "Emil"), ("moonshot", "[unclear]"))]
    (tmp_path / "readings.jsonl").write_text("\n".join(map(json.dumps, rows)))
    return tmp_path


def build(folder):
    return review.build(folder / "review", [folder / "readings.jsonl"], folder / "png", folder / "gold")


def test_only_disputed_fields_are_asked(folder):
    assert build(folder) == {"images": 1, "questions": 1}
    row, = json.loads((folder / "review" / "review.json").read_text())
    fields = row["cards"][0]["fields"]
    assert row["id"] == ID and [f for f in fields if fields[f]["open"]] == ["vorname"]
    assert sorted(fields["vorname"]["choices"]) == ["Emil", "Erich"]
    assert "glm" not in json.dumps(row)
    assert 0.5 < row["cards"][0]["view"][1] < 0.57  # where the writing starts


def test_test_reels_are_refused(folder):
    (folder / "gold" / "sample.json").write_text(json.dumps([{"id": ID, "reel": REEL, "frame": 10}]))
    with pytest.raises(SystemExit):
        build(folder)


def test_answers_are_kept_when_built_again(folder):
    build(folder)
    store = review.Store(folder / "review")
    assert store.save(ID, {"card": 0, "field": "vorname", "value": " Erich "}) == {}
    kept = store.answers(ID)["fields"]["0.vorname"]
    assert kept["value"] == "Erich" and sorted(kept["shown"]) == ["Emil", "Erich"]
    lines = (folder / "readings.jsonl").read_text().replace("Emil", "Erich")
    (folder / "readings.jsonl").write_text(lines)
    assert build(folder)["images"] == 1  # settled by now, but a person's answer is not dropped


def test_page(folder):
    build(folder)
    server = review.make_server(folder / "review", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def call(path, body=None, **headers):
        if body is not None:
            headers, body = {"Content-Type": "application/json", **headers}, json.dumps(body).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(
                    f"http://127.0.0.1:{server.server_port}{path}", body, headers)) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    try:
        assert call("/")[0] == 200 and call(f"/image/{ID}")[0] == 200
        assert call("/image/../review.json")[0] == 404 and call("/", Host="evil.example")[0] == 403
        url = f"/api/answer/{ID}"
        assert call(url, {"card": 5, "field": "vorname", "value": "x"})[0] == 400
        assert call(url, {"card": 0, "field": "gau", "value": "x"})[0] == 400
        assert call(url, [])[0] == 400
        late = {"card": 0, "field": "geb_datum", "value": "1.1.40"}
        assert json.loads(call(url, late)[1])["saved"] is False
        assert json.loads(call(url, late | {"confirmed": True})[1])["saved"] is True
        assert json.loads(call(url, {"card": 0, "field": "vorname", "value": "[unclear]"})[1])["saved"] is True
        assert json.loads(call(url, {"card": 0, "no_card": True})[1])["saved"] is True
        row, = json.loads(call("/api/list")[1])
        assert row["answers"]["no_card"] == [0] and set(row["answers"]["fields"]) == {"0.geb_datum", "0.vorname"}
        call(url, {"card": 0, "field": "vorname", "value": "Emil"})
        assert json.loads(call("/api/list")[1])[0]["answers"]["no_card"] == []
    finally:
        server.shutdown()
