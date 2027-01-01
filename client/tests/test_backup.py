import base64
import csv
import gzip
import io
import json

import pytest

from kartei import backup, gold

REEL, HIDDEN, EARLY = "A3340-MFOK-Z0001", "A3340-MFOK-Z0002", "A3340-MFOK-Z0003"
CROP = [0, 0, 1, 1]


def result(first, status="agreed", **more):
    name = {"status": "agreed", "value": "Zwarg", "readings": {"u1": "Zwarg", "u2": "Zwarg"}}
    return {"agreed": True, "cards": [{"nachname": name, "vorname": {"status": status, "value": first, "readings": {"u1": "Emil", "u2": None}, **more},
                                       "gau": {"status": "disputed", "value": None, "readings": {"u1": "Sachsen", "u2": "Baden"}}}]}


class Server:
    server, token = "http://x", "t"

    def __init__(self):
        a, b, c = "a" * 15, "b" * 15, "c" * 15
        crops = lambda *n: json.dumps([{"frame": x, "crop": CROP} for x in n])
        task = lambda i, reel, status, open_, *all_: {"id": i, "kind": "read", "reel": reel, "status": status, "frames": crops(*open_), "crops": crops(*all_)}
        self.tables = {
            "finals": [{"reel": REEL}, {"reel": HIDDEN}], "counts": [{"name": "frames_agreed", "n": 2}],
            "users": [{"id": "u1", "handle": "anna"}, {"id": "u2", "handle": "=ben"}],
            "leases": [{"user_id": "u1", "model": "glm", "kind": "read", "r2_key": "submissions/l1.json"}],
            "tasks": [task(a, REEL, "human", [12], 10, 11, 12), task(b, HIDDEN, "done", [1], 1), task(c, EARLY, "done", [1], 1)]}
        frames = lambda **f: json.dumps({"frames": {k[1:]: v for k, v in f.items()}}).encode()
        self.files = {
            "submissions/l1.json": b"{}", "review/x.jpg": b"jpg", "public/cards.csv": b"old",
            f"compared/{a}-2.json": frames(f10=result("=1+1"), f11=result("Emil") | {"agreed": False}, f12=result("x") | {"agreed": False}),
            f"compared/{a}-10-person-1700.json": frames(f11=result("Erich", "checked", by="=ben")),
            f"compared/{a}-10-final.json": frames(f11=result("Wrong")), f"compared/{a}-10.json": frames(f11=result("Older")),
            f"compared/{b}-2.json": frames(f1=result("Geheim")), f"compared/{c}-2.json": frames(f1=result("Early"))}
        self.sent, self.fetched = [], []

    def __call__(self, path, body=None):
        if body is not None:
            self.sent.append((path, body))
            return {"rows": 0}
        if path == "/admin/tables":
            return list(self.tables)
        if path.startswith("/admin/table/"):
            name, offset = path.removeprefix("/admin/table/").split("?offset=")
            return self.tables[name][int(offset):][:2]  # two rows at a time
        if "prefix=" in path:
            path, prefix = path.replace("prefix=compared/&", ""), "compared/"
        else:
            prefix = ""
        keys, start = sorted(k for k in self.files if k.startswith(prefix)), int(path.partition("cursor=")[2] or 0)
        return {"files": [[k, len(self.files[k])] for k in keys[start : start + 3]], "cursor": str(start + 3) if start + 3 < len(keys) else None}


@pytest.fixture
def api(monkeypatch):
    s = Server()

    def raw(api, path, data=None):
        if data is not None:
            s.files["public/" + path.rsplit("/", 1)[1]] = data
            return b"{}"
        key = path.partition("key=")[2]
        s.fetched.append(key)
        return s.files[key]

    monkeypatch.setattr(backup, "raw", raw)
    monkeypatch.setattr(backup.time, "sleep", lambda s: None)
    return s


def test_only_new_files_are_fetched(api, tmp_path):
    got = backup.save(api, tmp_path, "2026-12-28")
    assert got["new"] == 8 and "public/cards.csv" not in api.fetched
    assert backup.load(backup.latest(tmp_path)) == api.tables
    api.files["submissions/l2.json"] = b"{}"
    assert backup.save(api, tmp_path, "2026-12-29")["new"] == 1 and backup.latest(tmp_path).name == "2026-12-29.json.gz"


def test_incomplete_or_odd_backups_fail(api, tmp_path):
    del api.files["submissions/l1.json"]
    with pytest.raises(SystemExit):
        backup.save(api, tmp_path)
    assert not (tmp_path / "state").exists()
    api.files = {"../../evil": b"x"}
    with pytest.raises(ValueError):
        backup.save(api, tmp_path)


def test_old_copies_are_thinned_by_month(tmp_path):
    days = [f"2026-{m:02d}-{d:02d}.json.gz" for m in (1, 2, 3) for d in range(1, 29)]
    for d in [*days, "notes.txt"]:
        (tmp_path / d).write_text("")
    backup.thin(tmp_path)
    left = sorted(p.name for p in tmp_path.glob("*.gz"))
    assert left == ["2026-01-01.json.gz", "2026-02-01.json.gz", *days[-30:]] and (tmp_path / "notes.txt").exists()


def test_public_download(api, tmp_path):
    test = tmp_path / "gold"
    test.mkdir()
    folder = tmp_path / "b"
    backup.save(api, folder)
    with pytest.raises(SystemExit):  # without the test cards nothing is published
        backup.publish(api, folder, test)
    gold.write_json(test / "sample.json", [{"id": "x", "reel": HIDDEN, "frame": 1}])
    assert backup.publish(api, folder, test)["cards"] == 2
    [(path, piece)] = api.sent  # the viewer's search gets the same cards
    assert path == f"/admin/search/{REEL}" and (piece["from"], piece["to"]) == (0, 99_999)
    assert [c["frame"] for c in piece["cards"]] == [10, 11] and piece["cards"][1]["fields"]["gau"] == [None, "disputed"]
    text = api.files["public/cards.csv"].decode("utf-8-sig")
    first, second = csv.DictReader(io.StringIO(text))
    assert [first["frame"], second["frame"]] == ["10", "11"]  # 12 waits, other reels are hidden or not final
    assert first["vorname"] == "'=1+1" and second["checked_by"] == "'=ben"  # no formulas
    assert second["vorname"] == "Erich" and second["vorname_status"] == "checked"  # the newest result
    assert second["gau"] == "" and second["gau_status"] == "disputed" and second["geb_ort_status"] == "empty"
    assert second["austritt"] == "" and second["austritt_status"] == "unread"  # read before notes were asked for
    assert "Geheim" not in text and "Early" not in text
    rows = [json.loads(x) for x in gzip.decompress(api.files["public/cards.jsonl.gz"]).splitlines()]
    assert rows[0]["fields"]["vorname"]["value"] == "=1+1"
    assert rows[0]["fields"]["gau"]["readings"][0] == {"reader": "anna", "model": "glm", "value": "Sachsen"}


def test_a_finished_image_without_result_stops_the_export(api, tmp_path):
    backup.save(api, tmp_path)
    next((tmp_path / "files" / "compared").glob("a*-2.json")).unlink()
    with pytest.raises(SystemExit, match="frame 10"):
        backup.cards(tmp_path, set())


def test_restore(api, tmp_path):
    backup.save(api, tmp_path)
    backup.restore(api, tmp_path)
    steps = [b for p, b in api.sent if p == "/admin/restore"]
    assert steps[0]["step"] == "begin" and steps[-1]["step"] == "end"
    assert {b["table"]: b["rows"] for b in steps[1:-1]} == api.tables
    files = {b["key"]: base64.b64decode(b["data"]) for p, b in api.sent if p == "/admin/restore-file"}
    assert files == {k: v for k, v in api.files.items() if not k.startswith("public/")}


def test_search_pieces_cover_the_reel_and_keep_images_whole(api):
    rows = [{"reel": REEL, "frame": f, "card": c, "geb_datum_iso": None, "fields": {}} for f, c in [(3, 1), (3, 2), (7, 1), (8, 1), (8, 2)]]
    backup.to_search(api, rows, size=2)
    assert [(b["from"], b["to"], len(b["cards"])) for _, b in api.sent] == [(0, 6, 2), (7, 7, 1), (8, 99_999, 2)]


def test_a_correction_decided_during_the_backup_stays_in_the_search(api, tmp_path):
    (tmp_path / "gold").mkdir()
    gold.write_json(tmp_path / "gold" / "sample.json", [{"id": "x", "reel": HIDDEN, "frame": 1}])
    backup.save(api, tmp_path / "b")
    late = lambda reel, frame, first: json.dumps({"reel": reel, "frames": {str(frame): result(first, "checked", by="anna")}}).encode()
    api.files |= {f"compared/{'a' * 15}-10-person-1900.json": late(REEL, 10, "Neu"), f"compared/{'b' * 15}-2-person-1900.json": late(HIDDEN, 1, "Geheim")}
    backup.publish(api, tmp_path / "b", tmp_path / "gold")
    whole, fix = [b for p, b in api.sent if p.startswith("/admin/search/")]
    assert whole["cards"][0]["fields"]["vorname"][0] == "=1+1"
    assert (fix["from"], fix["to"], fix["cards"][0]["fields"]["vorname"]) == (10, 10, ["Neu", "checked"])
    assert "Geheim" not in json.dumps(api.sent)


def test_agreement_of_one_person_is_marked(api, tmp_path):
    a = "a" * 15
    api.tables["leases"] = [{"id": i, "user_id": "u1", "kind": "read", "family": f, "model": m, "created_at": at, "r2_key": "submissions/l1.json"}
                            for i, f, m, at in (("l2", "qwen", "opencode-go/qwen4-max", 2), ("l1", "anthropic", "claude-sonnet-5-6", 1))]
    api.tables["claims"] = [{"task_id": a, "lease_id": i, "user_id": "u1", "state": "accepted"} for i in ("l2", "l1")]
    name = {"status": "agreed", "value": "Zwarg", "one_person": True, "readings": {"u1+anthropic": "Zwarg", "u1+qwen": "Zwarg"}}
    checked = name | {"status": "checked", "by": "ben"}
    later = {"agreed": True, "cards": [{"nachname": name, "vorname": checked, "gau": {"status": "disputed", "value": None, "readings": {"u1": "Halle"}}}]}
    api.files[f"compared/{a}-11.json"] = json.dumps({"frames": {"10": later}}).encode()
    backup.save(api, tmp_path)
    fields = next(c for c in backup.cards(tmp_path, {HIDDEN}) if c["frame"] == 10)["fields"]
    assert (fields["nachname"]["status"], fields["nachname"]["value"]) == ("agreed_one_person", "Zwarg")
    assert [(r["reader"], r["model"]) for r in fields["nachname"]["readings"]] == [("anna", "claude-sonnet-5-6"), ("anna", "opencode-go/qwen4-max")]
    assert fields["vorname"]["status"] == "checked"
    assert fields["gau"]["readings"][0]["model"] == "claude-sonnet-5-6"  # an older result: their first model
    assert backup.found(10, 1, fields)["fields"]["nachname"] == backup.found(10, 1, {"nachname": name})["fields"]["nachname"] == ["Zwarg", "agreed_one_person"]
