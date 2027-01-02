import io
import json
import pickle
import urllib.error

import numpy as np
import pytest
from kartei import claude, reader, work

FAKE = """#!/usr/bin/env python3
import json, os, sys
if sys.argv[1:] == ["auth", "status"]:
    print(json.dumps({"loggedIn": True, "authMethod": os.environ["FAKE_AUTH"]})); sys.exit()
assert sys.argv[sys.argv.index("--tools") + 1] == "" and "--safe-mode" in sys.argv
assert not os.listdir(".")  # nothing of the person's is in reach
content = json.loads(sys.stdin.readline())["message"]["content"]
assert content[0]["type"] == "image"
with open(os.environ["FAKE_LOG"], "a") as f:  # the position after our own mark, also with parallel calls
    f.write("x"); f.flush(); calls = f.tell()
model = sys.argv[sys.argv.index("--model") + 1]
if calls > int(os.environ["FAKE_LIMIT"]):
    print(json.dumps({"type": "result", "is_error": True, "result": "You've hit your session limit"})); sys.exit(1)
print(json.dumps({"type": "result", "is_error": False, "result": json.dumps({"cards": [{"nachname": "Zwarg"}]}),
    "modelUsage": {model: {}}, "usage": {"input_tokens": 5, "output_tokens": 7}}))
"""


@pytest.fixture
def fake(tmp_path, monkeypatch):
    exe = tmp_path / "bin" / "claude"
    exe.parent.mkdir()
    exe.write_text(FAKE)
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(exe.parent), prepend=":")
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "log"))
    monkeypatch.setenv("FAKE_AUTH", "claude.ai")
    monkeypatch.setenv("FAKE_LIMIT", "99")
    return monkeypatch


def test_api_key_needs_permission(fake):
    assert claude.check_login(False) == "claude.ai"
    fake.setenv("FAKE_AUTH", "api_key")
    with pytest.raises(SystemExit, match="not a Claude subscription"):
        claude.check_login(False)
    assert claude.check_login(True) == "api_key"


def lease_api(sent):
    items = [{"id": g, "reel": "R", "frames": [{"frame": n, "crop": [0, 0, 1, 1]} for n in range(1, 5)]} for g in "ab"]

    def api(path, body=None):
        sent.append((path, body))
        return {"lease": "L", "items": items}
    return api


def test_stops_at_the_limit_and_hands_in_what_was_read(fake, capsys):
    fake.setenv("FAKE_LIMIT", "3")
    fake.setattr(work, "crops", lambda item: [(f["frame"], np.zeros((9, 9), np.uint8)) for f in item["frames"]])
    sent = []
    assert work.run_read(lease_api(sent), "claude", "claude-opus-5-6", None, 2) == 0
    path, body = sent[-1]
    assert path.endswith("/submit")
    rows = [r for g in body["results"].values() for r in g.values()]
    assert len(rows) == 8 and sum("cards" in r for r in rows) == 3
    assert "session limit" in capsys.readouterr().out


def test_limit_before_the_first_card_gives_the_work_back(fake):
    fake.setenv("FAKE_LIMIT", "0")
    fake.setattr(work, "crops", lambda item: [(f["frame"], np.zeros((9, 9), np.uint8)) for f in item["frames"]])
    sent = []
    with pytest.raises(SystemExit, match="session limit"):
        work.run_read(lease_api(sent), "claude", "claude-opus-5-6", None, 2)
    assert sent[-1][0].endswith("/release")


def test_complete_run_counts_images(fake):
    fake.setattr(work, "crops", lambda item: [(f["frame"], np.zeros((9, 9), np.uint8)) for f in item["frames"]])
    assert work.run_read(lease_api([]), "claude", "claude-opus-5-6", None, 2) == 8


def test_warning_stops_further_calls():
    c = claude.ClaudeCode("claude-opus-5-6", reader.PROMPT)
    ok = {"type": "result", "result": "{}", "modelUsage": {"claude-opus-5-6": {}}, "usage": {}}
    warn = {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed_warning"}}
    assert c.answer(json.dumps(ok))[0] == "{}" and c.limit is None
    c.answer(json.dumps(warn) + "\n" + json.dumps(ok))
    assert c.limit
    other = ok | {"modelUsage": {"claude-haiku-5-5": {}}}
    with pytest.raises(RuntimeError, match="instead of"):
        c.answer(json.dumps(other))


def test_card_limit_includes_hidden_tests():
    assert [work.groups_within(n) for n in (4, 8, 50, 500)] == [0, 1, 10, 12]


def test_scans_of_several_groups_keep_their_places(monkeypatch):
    monkeypatch.setattr(work, "crops", lambda item: [(n, f"{item['id']}{n}") for n in item["frames"]])
    got = work.fetch_all([{"id": g, "frames": [1, 2]} for g in "abcdef"])
    assert got == {(g, n): f"{g}{n}" for g in "abcdef" for n in (1, 2)}
    monkeypatch.setattr(work, "crops", lambda item: 1 / 0)
    with pytest.raises(ZeroDivisionError):  # so that the work is given back
        work.fetch_all([{"id": "a", "frames": [1]}])


def _missing(item):
    raise urllib.error.HTTPError("http://x/", 404, "Not Found", {}, io.BytesIO())


def test_an_error_of_the_archive_can_leave_its_process(monkeypatch):
    monkeypatch.setattr(work, "crops", _missing)
    with pytest.raises(OSError, match="R: .*404") as e:
        work._crops({"id": "a", "reel": "R", "frames": []})
    assert "404" in str(pickle.loads(pickle.dumps(e.value)))  # an HTTPError itself cannot be pickled
