from kartei import judge
from kartei.order import Film, in_order, key

NAMES = [(10, "Höfner"), (40, "Höne"), (60, "König"), (90, "Hönig"), (120, "Honigmann"), (150, "Honisch"), (200, "Hopf")]
FILM = Film(NAMES)


def card(nachname, **more):
    return {"nachname": nachname, "vorname": "Josef", "geb_datum": "14.8.1916", "nsdap_mitgl_nr": "6707062"} | more


def compare(frame, *names, film=FILM, books=None):
    rows = [(f"u{i}", fam, {str(frame): {"cards": [card(n)]}}) for i, (n, fam) in enumerate(zip(names, ("glm", "qwen", "claude")))]
    out = judge.compare([frame], rows, books, film)[frame]
    return out["agreed"], out["cards"][0]["nachname"]


def test_misread_names_drop_out_of_the_order():
    assert (60, "König") not in in_order(NAMES) and len(in_order(NAMES)) == 6
    assert key("von Böckmann") == key("Boeckmann") == "boeckmann" and key("Grohé") == "grohe"
    assert in_order([]) == []


def test_film_decides_between_two_read_surnames():
    agreed, name = compare(100, "Hönig", "König")
    assert agreed and name["status"] == "supported" and name["value"] == "Hönig"
    assert name["film"] == {"after": {"frame": 90, "surname": "Hönig"}, "before": {"frame": 120, "surname": "Honigmann"}}
    assert not compare(100, "Hönig", "Hönes")[0]  # both fit
    assert not compare(100, "Hönig", "[unclear]")[0]  # one reading and the order are not enough
    assert not compare(100, "Kunz", "König")[0]  # neither fits


def test_agreed_surname_in_the_wrong_place_gets_another_reader():
    agreed, name = compare(100, "König", "König")
    assert not agreed and name["status"] == "misplaced" and name["value"] == "König"
    agreed, name = compare(100, "König", "König", "Hönig")  # the third reader saw what fits
    assert agreed and name["status"] == "supported" and name["value"] == "Hönig"
    assert compare(100, "Hönig", "Hönig") == (True, compare(100, "Hönig", "Hönig", film=None)[1])


def test_film_is_silent_without_neighbours_or_for_names_that_sound_alike():
    assert compare(5, "König", "König")[0]  # nothing known before it
    assert compare(100, "König", "König", film=Film(NAMES[:3]))[0]
    mixed = Film([(1, "Haidacher"), (2, "Heidel"), (3, "Heiden"), (9, "Heider"), (12, "Heidt")])
    assert compare(5, "Haidn", "Haidn", film=mixed)[0]


def test_book_and_film_must_not_contradict():
    class Books:
        places = akten = None

        def find(self, _):
            return [{"kind": "address", "surname": "König", "common": False}]

    agreed, name = compare(100, "Hönig", "König", books=Books())
    assert not agreed and name["status"] == "disputed" and name["hints"]


def test_judge_uses_groups_read_together_and_settled_names(capsys):
    names = {100: ("Hönig", "König"), 130: ("Honold", "Honold")}
    leases = {fam: {"work": [{"task": "t", "id": "i"}], "data": {"results": {"i": {
        str(n): {"cards": [card(v[k])]} for n, v in names.items()}}}} for k, fam in enumerate(("glm", "qwen"))}
    sent = {}

    def api(path, body=None):
        if path == "/admin/finished":
            return []
        if path == "/admin/ready":
            return [{"id": "t", "reel": "R", "final": 0, "frames": [{"frame": n} for n in names],
                     "leases": [{"lease": f, "user": f, "family": f} for f in leases]}]
        if path == "/admin/names/R":
            return [[10, "Hoffmann"], [40, "Höne"], [90, "Hönig"], [200, "Hopf"]]
        if path.startswith("/admin/submission/"):
            return leases[path.rsplit("/", 1)[1]]
        sent[path] = body
        return [] if path == "/admin/pending" else {"status": "done"}

    judge.run_once(api, None)
    assert sent["/admin/settle/t"]["open"] == []
    assert sent["/admin/settle/t"]["names"] == [(100, "Hönig"), (130, "Honold")]
    assert "1 surnames settled by film order" in capsys.readouterr().out


def test_umlauts_are_filed_as_in_a_telephone_book():
    assert len(in_order([(1, "Gröschel"), (2, "Grözinger"), (3, "Grof"), (4, "Grogger"), (5, "Groh")])) == 5


def test_final_check_uses_whole_names_and_reopens_shared_errors(capsys):
    names = [[n, "Groh"] for n in range(1, 40)] + [[n, "Grohmann"] for n in range(40, 80)]
    names[19] = [20, "Grob"]
    assert Film(names).fits(20, "Grob") and Film(names, finished=True).fits(20, "Grob") is False
    pair = {"glm": "Groll", "qwen": "Grohmann"}
    leases = {fam: {"work": [{"task": "t", "id": "i"}], "data": {"results": {"i": {
        "60": {"cards": [card(v)]}, "61": {"cards": [card(v, vorname=fam)]}}}}} for fam, v in pair.items()}
    del names[59:61]
    sent = {}

    def api(path, body=None):
        if path == "/admin/finished":
            return [{"reel": "R", "groups": [{"id": "t", "frames": [{"frame": 60}, {"frame": 61}],
                                              "leases": [{"lease": f, "user": f, "family": f} for f in leases]}]}]
        if path == "/admin/names/R":
            return names
        if path.startswith("/admin/submission/"):
            return leases[path.rsplit("/", 1)[1]]
        sent[path] = body
        return [] if path in ("/admin/pending", "/admin/ready") else {"status": "done"}

    judge.run_once(api, None)
    assert sent["/admin/settle/t"]["open"] == [61]  # there the first name is disputed as well
    assert sent["/admin/settle/t"]["names"] == [(60, "Grohmann")] and sent["/admin/settle/t"]["final"]
    assert sent["/admin/finish/R"] == {"reopen": [20]}
    assert "1 waiting frames settled, 1 sent to another reader" in capsys.readouterr().out


def test_later_readers_may_have_seen_only_some_frames():
    a, b = ({"1": {"cards": [card("Groh")]}, "2": {"cards": [card("Groh")]}} for _ in range(2))
    out = judge.compare([1, 2], [("u", "glm", a), ("v", "qwen", b), ("w", "claude", {"2": {"cards": [card("Groh")]}})])
    assert out[1]["agreed"] and len(out[2]["cards"][0]["nachname"]["readings"]) == 3
