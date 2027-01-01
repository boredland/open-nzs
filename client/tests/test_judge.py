from kartei import gold, judge

ID = "A3340-MFOK-Z0097-00200"
A = {"nachname": "Zwarg", "vorname": "Erich", "geb_datum": "14.4.02", "nsdap_mitgl_nr": "2679094"}
B = {"nachname": "Zwarg", "vorname": "Emil", "geb_datum": "22.8.11", "nsdap_mitgl_nr": "1568206"}


def rows(*cards):
    return {"200": {"cards": list(cards)}}


def test_agreement_ignores_card_order_and_spelling_of_dates():
    a2 = A | {"geb_datum": "14. 4. 1902", "gau": "Halle"}
    out = judge.compare([200], [("u1", "qwen", rows(A, B)), ("u2", "google", rows(B, a2))])
    assert out[200]["agreed"]
    assert out[200]["cards"][0]["nachname"]["status"] == "agreed"
    assert out[200]["cards"][0]["gau"]["status"] == "disputed"  # recorded, but does not hold up the group


def test_disagreement_and_missing_card():
    assert not judge.compare([200], [("u1", "qwen", rows(A)), ("u2", "google", rows(A | {"nachname": "Zwang"}))])[200]["agreed"]
    assert not judge.compare([200], [("u1", "qwen", rows(A, B)), ("u2", "google", rows(A))])[200]["agreed"]
    assert judge.compare([200], [("u1", "qwen", rows()), ("u2", "google", rows())]) == {200: {"agreed": True, "cards": []}}


def test_third_reader_settles():
    three = [("u1", "qwen", rows(A)), ("u2", "google", rows(A | {"nachname": "Zwang"})), ("u3", "glm", rows(A))]
    out = judge.compare([200], three)[200]
    assert out["agreed"] and out["cards"][0]["nachname"]["value"] == "Zwarg"


def test_test_cards_are_scored_and_errors_reopened(tmp_path):
    (tmp_path / "labels").mkdir()
    gold.write_json(tmp_path / "sample.json", [{"id": ID, "reel": ID[:-6], "frame": 200}])
    store = gold.Store(tmp_path)
    store.save(ID, {"status": "ok", "cards": [A]})
    work = [{"id": "x", "reel": ID[:-6], "task": None}, {"id": "y", "reel": "r", "task": "t1"}]
    data = {"results": {"x": rows(A | {"vorname": "Fritz"}), "y": {"1": {"error": "timeout"}}}}
    assert judge.check_read(work, data, store) == {"redo": ["t1"], "gold_right": 3, "gold_total": 4}


def test_notes_never_hold_up_a_card_and_only_count_if_asked():
    def asked(card, notes=True):
        return {"200": {"cards": [card], **({"notes": True} if notes else {})}}

    left = A | {"austritt": "Gestr. lt Schles Nov. 31 u. A.", "wehrmacht": "W. M. 4.34"}
    out = judge.compare([200], [("u1", "qwen", asked(left)), ("u2", "google", asked(A | {"austritt": "gestr. lt. Schles. Nov. 1931 u. h."}))])[200]
    assert out["agreed"]
    card = out["cards"][0]
    assert card["austritt"]["status"] == "agreed" and card["austritt"]["value"] == "Gestr. lt Schles Nov. 31 u. A."
    assert card["wehrmacht"]["status"] == "disputed" and card["gestorben"]["status"] == "empty"
    # A reader with the older instructions says nothing about notes
    out = judge.compare([200], [("u1", "qwen", asked(left)), ("u2", "google", asked(A, False))])[200]["cards"][0]
    assert out["austritt"]["status"] == "single" and "gestorben" not in out
    assert "austritt" not in judge.compare([200], [("u1", "qwen", rows(A)), ("u2", "google", rows(A))])[200]["cards"][0]


def test_two_models_of_the_owner_count_but_are_marked():
    name = lambda out: out[200]["cards"][0]["nachname"]
    out = judge.compare([200], [("o+anthropic", "anthropic", rows(A)), ("o+qwen", "qwen", rows(A))])
    assert out[200]["agreed"] and name(out)["status"] == "agreed" and name(out)["one_person"]
    assert set(name(out)["readings"]) == {"o+anthropic", "o+qwen"} and out[200]["cards"][0]["nsdap_mitgl_nr"]["one_person"]
    assert not judge.compare([200], [("o", "anthropic", rows(A)), ("o", "qwen", rows(A))])[200]["agreed"]  # anybody else
    left = {"200": {"cards": [A | {"austritt": "31.8.28"}], "notes": True}}  # the same for notes
    out = judge.compare([200], [("o+anthropic", "anthropic", left), ("o+qwen", "qwen", left)])[200]["cards"][0]["austritt"]
    assert out["status"] == "agreed" and out["one_person"]
    out = judge.compare([200], [("o+anthropic", "anthropic", rows(A)), ("o+qwen", "qwen", rows(A)), ("u", "glm", rows(A))])
    assert "one_person" not in name(out)  # another person confirms it
    young = A | {"geb_datum": "14.4.32"}  # implausible values need three people
    out = judge.compare([200], [("o+anthropic", "anthropic", rows(young)), ("o+qwen", "qwen", rows(young)), ("u", "glm", rows(young))])
    assert out[200]["cards"][0]["geb_datum"]["one_person"]


def test_only_the_owner_gets_two_voices():
    def api(path):
        return {"work": [{"id": "x", "task": "t"}], "data": {"results": {"x": rows(A)}}}
    group = lambda owner: {"id": "t", "frames": [{"frame": 200}], "leases": [
        {"lease": "1", "user": "o", "family": "anthropic", "owner": owner}, {"lease": "2", "user": "o", "family": "qwen", "owner": owner},
        {"lease": "3", "user": "u", "family": "glm", "owner": False}]}
    assert [r[0] for r in judge.fetch(api, group(True), {})[1]] == ["o+anthropic", "o+qwen", "u"]
    assert [r[0] for r in judge.fetch(api, group(False), {})[1]] == ["o", "o", "u"]
