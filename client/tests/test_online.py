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
        if what == "suggestions":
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


class Finished:
    """One finished image with two cards. The newer file holds what a person decided before."""

    TASK = "a" * 15

    def __init__(self, version="v1"):
        card = lambda first, town: {"nachname": {"status": "agreed", "value": "Zwarg", "readings": {"u1": "Zwarg"}},
                                    "vorname": {"status": "checked", "value": first, "by": "Dora", "readings": {"u1": "Emil"}},
                                    "wohnort": {"status": "disputed", "value": None, "readings": {"u1": "Colditz", "u2": "Collm"}},
                                    "geb_datum": {"status": "agreed", "value": town, "readings": {}}}
        frames = lambda first: {"frames": {"10": {"agreed": True, "cards": [card("Anna", "1.2.03"), card(first, "14.4.02")]}}}
        self.files = {f"compared/{self.TASK}-2.json": frames("Old"), f"compared/{self.TASK}-2-person-5.json": frames("Erich")}
        self.version, self.answers, self.sent = version, [], []
        self.suggestions = [{"reel": REEL, "frame": 10, "card": 2, "field": "wohnort", "values": ["Leisnig"]}]

    def __call__(self, path, body=None):
        what = path.removeprefix("/admin/")
        if body is not None and not what.startswith("closed/"):
            self.sent.append((what, body))
            if what == "suggestions":
                self.suggestions = []
            return {}
        if what.startswith("closed/"):
            return [{"id": self.TASK, "leases": [], "frames": [{"frame": 10, "crop": CROP, "version": self.version}]}] if body["frames"] == [10] else []
        if what.startswith("files?prefix="):
            return {"files": [[k, 1] for k in self.files if k.startswith(what.partition("=")[2])], "cursor": None}
        if what.startswith("file?key="):
            return self.files[what.partition("=")[2]]
        return {"suggestions": self.suggestions, "review": self.answers, "waiting": []}[what]


@pytest.mark.parametrize("version", ["v1", None])
def test_a_correction_changes_one_field_and_nothing_else(api, tmp_path, version):
    api = Finished(version)
    assert online.sync(api, tmp_path, None) == 1
    (_, question), = api.sent
    name, asks = question["id"], question["cards"][1]["fields"]
    assert name.startswith(f"{REEL}-00010.") and question["cards"][0]["fields"] == {}
    assert sorted(asks["wohnort"]["choices"]) == ["Colditz", "Collm", "Leisnig"] and "new" not in json.dumps(asks)

    api.answers = [{"id": name, "need": 2, "answers": says("anna", card=1, wohnort="Leisnig")}]
    api.sent = []
    assert online.sync(api, tmp_path, None) == 0 and not api.sent  # one person is not enough
    api.answers[0]["answers"] += says("ben", card=1, wohnort="Leisnig")
    assert online.sync(api, tmp_path, None) == 1
    (fix, body), (search, shown), (close, credit) = api.sent
    first, second = body["result"]["frames"][10]["cards"]
    assert fix == f"correct/{api.TASK}" and first["wohnort"]["status"] == "disputed"
    assert (second["wohnort"]["value"], second["wohnort"]["status"], second["wohnort"]["by"]) == ("Leisnig", "checked", "Anna + Ben")
    assert second["vorname"] == {"status": "checked", "value": "Erich", "by": "Dora", "readings": {"u1": "Emil"}}  # an earlier decision stays
    assert body["checked"] == [(10, version or f"correction-{name}")] and body["names"] == [(10, "Zwarg"), (10, "Zwarg")]
    assert search == f"search/{REEL}" and shown["from"] == shown["to"] == 10
    assert shown["cards"][1]["fields"]["wohnort"] == ["Leisnig", "checked"] and shown["cards"][1]["born"] == "1902-04-14"
    assert close == f"review/{name}/close" and credit == {"credits": ["anna", "ben"]}
    api.sent = []
    assert online.sync(api, tmp_path, None) == 0 and not api.sent  # once only


def test_trusted_people_correct_alone_and_unreadable_empties_the_field(api, tmp_path):
    api = Finished()
    online.sync(api, tmp_path, None)
    api.answers = [{"id": api.sent[0][1]["id"], "need": 2, "answers": says("anna", card=1, wohnort="[unclear]")}]
    api.sent = []
    online.sync(api, tmp_path, None, {"Anna"})
    town = api.sent[0][1]["result"]["frames"][10]["cards"][1]["wohnort"]
    assert (town["value"], town["status"]) == (None, "unreadable") and api.sent[1][1]["cards"][1]["fields"]["wohnort"] == [None, "unreadable"]


@pytest.mark.parametrize("card, test", [(3, False), (2, True)])
def test_suggestions_that_do_not_fit_are_put_aside(api, tmp_path, card, test):
    api = Finished()
    api.suggestions[0]["card"] = card
    if test:
        (tmp_path / "gold").mkdir()
        gold.write_json(tmp_path / "gold" / "sample.json", [{"id": "x", "reel": REEL, "frame": 1}])
    online.sync(api, tmp_path / "online", tmp_path / "gold")
    assert [(p, b["cards"]) for p, b in api.sent] == [("suggestions", None)]


def test_spelling_alone_needs_real_agreement(api, tmp_path):
    api = Finished()
    api.suggestions[0] |= {"field": "nachname", "values": ["Zwärg"]}
    for f in api.files.values():
        for c in f["frames"]["10"]["cards"]:
            c["nachname"] = {"status": "agreed", "value": "Zwaerg", "readings": {"u1": "Zwaerg", "u2": "ZWAERG", "u3": "Zwerg"}}
    online.sync(api, tmp_path, None)
    name, ask = api.sent[0][1]["id"], api.sent[0][1]["cards"][1]["fields"]["nachname"]
    assert sorted(ask["choices"]) == ["Zwaerg", "Zwerg", "Zwärg"]  # both spellings, readers' variants once
    api.answers = [{"id": name, "need": 2, "answers": says("anna", card=1, nachname="Zwärg") + says("ben", card=1, nachname="Zwaerg")}]
    api.sent = []
    online.sync(api, tmp_path, None)
    assert api.sent == [(f"review/{name}/need", {"need": 3})]
    api.answers[0]["answers"] += says("cem", card=1, nachname="Zwärg")
    online.sync(api, tmp_path, None)
    assert api.sent[1][1]["result"]["frames"][10]["cards"][1]["nachname"]["value"] == "Zwärg"


def test_decisions_go_on_while_the_archive_is_down(api, tmp_path, monkeypatch):
    api = Finished()
    online.sync(api, tmp_path, None)
    api.answers = [{"id": api.sent[0][1]["id"], "need": 2, "answers": says("anna", card=1, wohnort="Leisnig") + says("ben", card=1, wohnort="Leisnig")}]
    api.suggestions = [{"reel": REEL, "frame": 10, "card": 1, "field": f, "values": ["x"]} for f in ("gau", "ortsgr", "strasse")]
    api.sent, tries = [], []

    def down(url):
        tries.append(url)
        raise OSError("down")

    monkeypatch.setattr(online, "HttpRangeFile", down)
    assert online.sync(api, tmp_path, None) == 1  # the decision; the suggestions wait
    assert [p.split("/")[0] for p, _ in api.sent] == ["correct", "search", "review"] and len(tries) == 2 and len(api.suggestions) == 3
