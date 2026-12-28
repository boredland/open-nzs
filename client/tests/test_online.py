import json

import numpy as np
import pytest

from kartei import gold, online

REEL = "A3340-MFOK-Z0001"
CROP = [0, 0, 1, 1]


def row(*fields, cards=1):
    q = {f: {"open": f in fields, "value": None, "choices": ["Zwarg", "Zwang"]} for f in ("nachname", "vorname", "geb_datum")}
    return {"id": f"{REEL}-00010", "reel": REEL, "frame": 10, "cards": [{"fields": q}] * cards}


def says(user, card=0, **values):
    return [{"user": user, "handle": user.title(), "card": card, "field": "" if f == "gone" else f, "value": v, "at": 1000}
            for f, v in values.items()]


def test_two_people_must_agree():
    r = row("nachname", "geb_datum")
    a = says("anna", nachname="Zwarg", geb_datum="3.4.02")
    assert online.settle(r, a, set()) == (None, [])
    assert online.settle(r, a + says("ben", nachname="Zwang", geb_datum="03.04.1902"), set()) == (None, [])
    answer, credit = online.settle(r, a + says("ben", nachname="Zwang", geb_datum="03.04.1902") + says("cem", nachname="Zwarg", geb_datum="3.4.02"), set())
    assert answer["fields"]["0.nachname"]["value"] == "Zwarg" and answer["fields"]["0.geb_datum"]["value"] == "3.4.02"
    assert credit == ["anna", "cem"] and answer["by"] == "Anna + Ben + Cem"


def test_a_tie_or_empty_and_unreadable_answers():
    r = row("vorname")
    tie = [x for u, v in (("a", "Emil"), ("b", "Emil"), ("c", "Erich"), ("d", "Erich")) for x in says(u, vorname=v)]
    assert online.settle(r, tie, set())[0] is None
    for v in ("", "[unclear]"):
        assert online.settle(r, says("a", vorname=v) + says("b", vorname=v), set())[0]["fields"]["0.vorname"]["value"] == v
    assert online.settle(r, says("a", vorname="") + says("b", vorname="[unclear]"), set())[0] is None


def test_trusted_people_decide_alone():
    votes = says("anna", vorname="Emil") + says("ben", vorname="Emil") + says("cem", vorname="Erich")
    answer, credit = online.settle(row("vorname"), votes, {"cem"})
    assert answer["fields"]["0.vorname"]["value"] == "Erich" and credit == ["cem"] and answer["by"] == "Cem"


def test_no_card_front():
    r = row("vorname", cards=2)
    votes = [x for u in ("a", "b") for x in says(u, gone="no_card") + says(u, card=1, vorname="Erich")]
    answer, _ = online.settle(r, votes, set())
    assert answer["no_card"] == [0] and list(answer["fields"]) == ["1.vorname"]
    mixed = says("a", gone="no_card") + says("b", vorname="Erich")
    assert online.settle(row("vorname"), mixed, set())[0] is None


class Coordinator:
    """One group with two frames on which readers disagree about the first name."""

    def __init__(self):
        self.open, self.page, self.answers, self.settled, self.closed, self.need = [10, 11], {}, [], [], {}, {}

    def __call__(self, path, body=None):
        what = path.removeprefix("/admin/")
        if what == "waiting":
            return [REEL] if self.open else []
        if what.startswith("people/"):
            return [{"id": "t", "frames": [{"frame": n, "crop": CROP} for n in self.open],
                     "leases": [{"lease": f, "user": f, "family": f} for f in ("glm", "qwen")]}] if self.open else []
        if what.startswith("submission/"):
            first = "Emil" if what.endswith("glm") else "Erich"
            card = {"nachname": "Zwarg", "vorname": first, "geb_datum": "14.4.02", "nsdap_mitgl_nr": "2679094"}
            return {"work": [{"id": "g", "task": "t"}], "data": {"results": {"g": {str(n): {"cards": [card]} for n in (10, 11)}}}}
        if what.startswith(("names/", "closed/")):
            return []
        if what == "review":
            return self.answers
        if what.startswith("settle/"):
            self.settled.append(body)
            self.open = body["open"]
            return {"status": "human"}
        name, _, verb = what.removeprefix("review/").partition("/")
        {"": self.page, "need": self.need, "close": self.closed}[verb][name] = body
        return {}


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(online, "HttpRangeFile", lambda url: url)
    monkeypatch.setattr(online.pypdfium2, "PdfDocument", lambda f: f)
    monkeypatch.setattr(online.imaging, "render", lambda *a: np.full((1000, 700), 255, np.uint8))
    return Coordinator()


def test_a_card_from_question_to_result(api, tmp_path):
    folder, name = tmp_path / "online", f"{REEL}-00010"
    assert online.sync(api, folder, None) == 2
    assert sorted(api.page) == [name, f"{REEL}-00011"] and "glm" not in json.dumps(api.page[name]["cards"])
    assert online.sync(api, folder, None) == 0  # nothing twice

    api.answers = [{"id": name, "need": 2, "answers": says("anna", vorname="Erich") + says("ben", vorname="Emil")}]
    online.sync(api, folder, None)
    assert api.need == {name: {"need": 3}} and not api.settled
    api.answers[0]["answers"] += says("cem", vorname="Erich")
    assert online.sync(api, folder, None) == 2  # settled and taken off the page
    first = api.settled[0]["result"]["frames"][10]["cards"][0]["vorname"]
    assert (first["value"], first["status"], first["by"]) == ("Erich", "checked", "Anna + Cem")
    assert api.closed == {name: {"credits": ["anna", "cem"]}} and api.open == [11]


def test_reels_with_test_cards_stay_off_the_page(api, tmp_path):
    gold.write_json(tmp_path / "sample.json", [{"id": "x", "reel": REEL, "frame": 1}])
    assert online.sync(api, tmp_path / "online", tmp_path) == 0 and not api.page
