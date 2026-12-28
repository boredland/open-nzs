import json
import threading
import urllib.error
import urllib.request

import cv2
import numpy as np
import pytest

from kartei import gold, review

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
    assert build(folder) == {"images": 1, "questions": 1, "finished": 1}
    done, row = json.loads((folder / "review" / "review.json").read_text())
    assert done["frame"] == 11 and not any(f["open"] for f in done["cards"][0]["fields"].values())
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
    assert build(folder) == {"images": 1, "questions": 1, "finished": 1}  # settled by now, but a person's answer is not dropped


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
        _, row = json.loads(call("/api/list")[1])
        assert row["answers"]["no_card"] == [0] and set(row["answers"]["fields"]) == {"0.geb_datum", "0.vorname"}
        call(url, {"card": 0, "field": "vorname", "value": "Emil"})
        assert json.loads(call("/api/list")[1])[1]["answers"]["no_card"] == []
    finally:
        server.shutdown()


def test_answers_become_training_data(folder):
    build(folder)
    store, out = review.Store(folder / "review"), folder / "out"
    assert gold.export_training([folder / "review"], folder / "gold", out)["corrected_fields"] == 0  # not answered yet
    store.save(ID, {"card": 0, "field": "vorname", "value": "Erich"})
    store.save(ID, {"card": 0, "field": "nachname", "value": "Zwang"})  # all models were wrong
    counts = gold.export_training([folder / "review"], folder / "gold", out)
    assert counts["train"] + counts["validation"] == 1
    line = json.loads("".join(p.read_text() for p in out.glob("*.jsonl")))
    assert line["answer"] == {"cards": [A | {"nachname": "Zwang"}]} and "gau" not in line["fields"]
    assert {(c["model"], c["human"]) for c in line["corrections"]} == {("Emil", "Erich"), ("Zwarg", "Zwang")}
    (folder / "gold" / "sample.json").write_text(json.dumps([{"id": "x", "reel": REEL, "frame": 99}]))
    with pytest.raises(SystemExit, match="both folders"):
        gold.export_training([folder / "review"], folder / "gold", out)


class Coordinator:
    """Has the three readings of both frames; frame 10 waits for a person, frame 11 is finished."""

    def __init__(self, folder):
        self.rows = [json.loads(x) for x in (folder / "readings.jsonl").read_text().splitlines()]
        self.settled, self.waiting, self.versions = [], [10, 12], {}

    def __call__(self, path, body=None):
        if path.startswith("/admin/names/"):
            return []
        if path.startswith("/admin/people/"):
            return [self.group({"frame": n} for n in self.waiting)]
        if path.startswith("/admin/closed/"):
            return [self.group({"frame": n, "version": self.versions.get(n)} for n in body["frames"] if n not in self.waiting)]
        if path.startswith("/admin/submission/"):
            fam = path.rsplit("/", 1)[1]
            found = {str(r["frame"]): {"cards": r["cards"]} for r in self.rows if r["family"] == fam}
            return {"work": [{"id": "i", "task": "t"}], "data": {"results": {"i": found | {"12": {"cards": [A | {"vorname": fam}]}}}}}
        self.settled.append((path, body))
        self.waiting = body.get("open", self.waiting)
        self.versions |= dict(body.get("checked", []))
        return {}

    def group(self, frames):
        return {"id": "t", "frames": list(frames),
                "leases": [{"lease": f, "user": f"u-{f}", "family": f} for f in ("glm", "qwen", "moonshot")]}


def test_answers_go_to_the_coordinator(folder):
    build(folder)
    store, api = review.Store(folder / "review"), Coordinator(folder)
    assert review.submit(api, folder / "review", "me")["settled"] == 0 and not api.settled
    store.save(ID, {"card": 0, "field": "vorname", "value": "Erich"})
    assert review.submit(api, folder / "review", "me") == {"answered": 1, "partly": 0, "settled": 1, "alone": 0, "arbitrated": 0, "corrected": 0, "do_not_fit": 0}
    (path, body), = api.settled
    card, = body["result"]["frames"][10]["cards"]
    assert path == "/admin/settle/t" and body["open"] == [12] and body["names"] == [(10, "Zwarg")] and body["checked"][0][0] == 10
    assert card["vorname"]["status"] == "checked" and card["vorname"]["by"] == "me"
    assert card["nachname"]["status"] == "agreed"
    again = {"answered": 1, "partly": 0, "settled": 0, "alone": 0, "arbitrated": 0, "corrected": 0, "do_not_fit": 0}
    assert review.submit(api, folder / "review", "me") == again and len(api.settled) == 1  # nothing twice
    store.save(ID, {"card": 0, "field": "vorname", "value": "Emil"})  # changed their mind
    assert review.submit(api, folder / "review", "me") == again | {"corrected": 1}
    assert api.settled[1][1]["result"]["frames"][10]["cards"][0]["vorname"]["value"] == "Emil"


def test_finished_frames_can_be_corrected(folder):
    build(folder)
    store, api = review.Store(folder / "review"), Coordinator(folder)
    store.save(f"{REEL}-00011", {"card": 0, "field": "nachname", "value": "Zwang"})
    assert review.submit(api, folder / "review", "me") == {"answered": 1, "partly": 0, "settled": 0, "alone": 0, "arbitrated": 0, "corrected": 1, "do_not_fit": 0}
    (path, body), = api.settled
    assert path == "/admin/correct/t" and body["names"] == [(11, "Zwang")]
    assert body["result"]["frames"][11]["cards"][0]["nachname"]["value"] == "Zwang"


def test_submit_with_other_readings_or_no_card(folder):
    build(folder)
    store, api = review.Store(folder / "review"), Coordinator(folder)
    store.save(ID, {"card": 0, "no_card": True})
    for r in api.rows:
        r["cards"] = r["cards"] * 2
    assert review.submit(api, folder / "review", "me")["do_not_fit"] == 1 and not api.settled
    api = Coordinator(folder)
    assert review.submit(api, folder / "review", "me")["settled"] == 1
    assert api.settled[0][1]["result"]["frames"][10]["cards"] == [] and api.settled[0][1]["names"] == []


def test_unreadable_closes_a_field(folder):
    build(folder)
    store, api = review.Store(folder / "review"), Coordinator(folder)
    store.save(ID, {"card": 0, "field": "vorname", "value": "[unclear]"})
    review.submit(api, folder / "review", "me")
    card, = api.settled[0][1]["result"]["frames"][10]["cards"]
    assert card["vorname"]["status"] == "unreadable" and card["vorname"]["value"] is None


def test_questions_follow_the_coordinator(folder):
    api = Coordinator(folder)
    for r in api.rows:  # over there the first name is settled and the birth date open, with a reading less
        r["cards"] = [r["cards"][0] | {"vorname": "Erich", "geb_datum": {"glm": "14.4.02", "qwen": "14.4.07"}.get(r["family"], "[unclear]")}] if r["frame"] == 10 else r["cards"]

    def make():
        return review.build(folder / "review", [folder / "readings.jsonl"], folder / "png", folder / "gold", api=api)

    def fields():
        row = next(r for r in json.loads((folder / "review" / "review.json").read_text()) if r["id"] == ID)
        return row["cards"][0]["fields"]

    build(folder)
    review.Store(folder / "review").save(ID, {"card": 0, "field": "vorname", "value": "Emil"})
    assert review.submit(api, folder / "review", "me")["do_not_fit"] == 1  # nobody asked for the birth date
    make()  # a started frame gets the missing question and keeps the other
    assert fields()["vorname"]["open"] and fields()["geb_datum"]["open"]
    assert review.submit(api, folder / "review", "me")["partly"] == 1
    (folder / "review" / "answers" / f"{ID}.json").unlink()
    make()  # a new one only asks what is open there, but offers every value
    assert [f for f, q in fields().items() if q["open"]] == ["geb_datum"]
    assert sorted(fields()["geb_datum"]["choices"]) == ["14.4.02", "14.4.07"] and "Emil" in fields()["vorname"]["choices"]


def test_what_needs_no_person_is_finished(folder):
    build(folder)
    store, api = review.Store(folder / "review"), Coordinator(folder)
    api.waiting = [10, 11, 12]
    store.save(ID, {"card": 0, "field": "vorname", "value": "Erich"})
    counts = review.submit(api, folder / "review", "me")
    assert counts["settled"] == 1 and counts["alone"] == 1 and api.waiting == [12]
    assert api.settled[-1][1]["final"] and set(api.settled[-1][1]["result"]["frames"]) == {11}


def arbitrate(folder, api, **own):
    (folder / "review" / "arbiter.jsonl").write_text("\n".join(json.dumps(
        {"reel": REEL, "frame": n, "model": "strong", "cards": [A | own]}) for n in (10, 12)))
    review.build(folder / "review", [folder / "readings.jsonl"], folder / "png", folder / "gold", api=api)
    row = next(r for r in json.loads((folder / "review" / "review.json").read_text()) if r["id"] == ID)
    return {f for f, q in row["cards"][0]["fields"].items() if q["open"]}


def test_arbiter_settles_what_another_reader_saw(folder):
    build(folder)
    api = Coordinator(folder)
    assert arbitrate(folder, api, vorname="Egon") == {"vorname"}  # nobody else read that
    assert arbitrate(folder, api, vorname="[unclear]") == {"vorname"}
    assert arbitrate(folder, api, vorname="Emil") == set()
    counts = review.submit(api, folder / "review", "me")
    assert counts["alone"] == counts["arbitrated"] == 1 and api.waiting == [12]
    (_, body), = api.settled
    card, = body["result"]["frames"][10]["cards"]
    assert card["vorname"]["status"] == "arbitrated" and card["vorname"]["value"] == "Emil" and card["vorname"]["by"] == "strong"


def test_arbiter_leaves_numbers_places_and_odd_dates_to_a_person(folder):
    build(folder)
    api = Coordinator(folder)
    first = {"glm": "2679094", "qwen": "2679095"}
    for r in api.rows:
        r["cards"] = [A | {"nsdap_mitgl_nr": first.get(r["family"], "[unclear]")}]
    assert arbitrate(folder, api) == {"nsdap_mitgl_nr"}
    for r in api.rows:
        r["cards"] = [A | {"geb_datum": {"glm": "14.4.02", "qwen": "14.4.42"}.get(r["family"], "[unclear]")}]
    assert arbitrate(folder, api, geb_datum="14.4.42") == {"geb_datum"}
    for r in api.rows:
        r["cards"] = [A | {"nachname": {"glm": "Zwarg", "qwen": "Zworg"}.get(r["family"], "[unclear]")}]
    assert arbitrate(folder, api, nachname="Zworg") == set()  # no neighbours known
    film = review.Film([(n, "Zwarg") for n in (*range(1, 10), *range(11, 20))], True)
    result = {10: {"agreed": False, "cards": [{"nachname": {"status": "disputed", "value": None, "readings": {"a": "Zwarg", "b": "Bauer"}}}]}}
    arbiter = review.Arbiter(folder / "review")
    arbiter.rows[REEL, 10]["cards"] = [{"nachname": "Bauer"}]
    assert not arbiter.decide(REEL, result, film)[10]["agreed"]
    arbiter.rows[REEL, 10]["cards"] = [{"nachname": "Zwarg"}]
    assert arbiter.decide(REEL, result, film)[10]["agreed"]


def test_nothing_is_learned_from_the_arbiter(folder):
    build(folder)
    api = Coordinator(folder)
    arbitrate(folder, api, vorname="Emil")
    review.Store(folder / "review").save(ID, {"card": 0, "field": "nachname", "value": "Zwang"})
    row, = review.training_rows(folder / "review")
    assert "vorname" not in row["fields"] and "vorname" not in row["answer"]["cards"][0]
    assert row["answer"]["cards"][0]["nachname"] == "Zwang"
