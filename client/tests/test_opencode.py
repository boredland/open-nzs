import json

import numpy as np
import pytest
from kartei import cli, opencode, reader, work

FAKE = """#!/usr/bin/env python3
import json, os, sys
if sys.argv[1:] == ["auth", "list"]:
    print(os.environ["FAKE_AUTH"]); sys.exit()
assert sorted(os.listdir(".")) == ["card.png", "opencode.json"] and not os.listdir(os.environ["XDG_CONFIG_HOME"])
assert os.environ["OPENCODE_DISABLE_CLAUDE_CODE"] == "1"
assert not {"OPENCODE_CONFIG", "OPENCODE_CONFIG_DIR", "OPENCODE_CONFIG_CONTENT"} & os.environ.keys()
agent = json.load(open("opencode.json"))["agent"]["card"]
assert agent["tools"] == {"*": False} and agent["permission"] == {"*": "deny"} and "microfilm" in agent["prompt"]
assert "--standalone" in sys.argv and "--auto" not in sys.argv
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write("x"); f.flush(); calls = f.tell()
if calls > int(os.environ["FAKE_LIMIT"]):
    print(json.dumps({"type": "error", "error": {"type": "provider.go-limit", "message": "OpenCode Go 5-hour usage limit reached."}})); sys.exit(1)
print(json.dumps({"type": "step_start", "part": {}}))
print(json.dumps({"type": "text", "part": {"text": json.dumps({"cards": [{"nachname": "Zwarg"}]})}}))
print(json.dumps({"type": "step_finish", "part": {"reason": "stop", "tokens": {"input": 5, "output": 7, "reasoning": 2, "cache": {"read": 1, "write": 3}}}}))
"""
MODEL = "opencode-go/qwen4-max"


@pytest.fixture
def fake(tmp_path, monkeypatch):
    exe = tmp_path / "bin" / "opencode"
    exe.parent.mkdir()
    exe.write_text(FAKE)
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(exe.parent), prepend=":")
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "log"))
    monkeypatch.setenv("FAKE_AUTH", "OpenCode Go  OpenCode Go  stored")
    monkeypatch.setenv("FAKE_LIMIT", "99")
    for name in ("OPENCODE_CONFIG", "OPENCODE_CONFIG_DIR", "OPENCODE_CONFIG_CONTENT"):  # the person's own, to be left out
        monkeypatch.setenv(name, "x")
    monkeypatch.setattr(opencode, "USAGE", tmp_path / "usage.json")
    monkeypatch.setattr(work, "crops", lambda item: [(f["frame"], np.zeros((9, 9), np.uint8)) for f in item["frames"]])
    return monkeypatch


def lease_api(sent):
    items = [{"id": g, "reel": "R", "frames": [{"frame": n, "crop": [0, 0, 1, 1]} for n in range(1, 5)]} for g in "ab"]

    def api(path, body=None):
        sent.append((path, body))
        return {"lease": "L", "items": items}
    return api


def test_only_the_plan_is_used(fake):
    opencode.check_login(MODEL)
    with pytest.raises(SystemExit, match="only uses the OpenCode Go plan"):
        opencode.check_login("opencode/qwen4-max")
    fake.setenv("FAKE_AUTH", "Anthropic  ANTHROPIC_API_KEY  environment")
    with pytest.raises(SystemExit, match="sign in"):
        opencode.check_login(MODEL)


def test_complete_run_counts_images_and_the_day(fake):
    sent = []
    assert work.run_read(lease_api(sent), "opencode", MODEL, None, 2) == 8
    assert sent[0][1]["model"] == MODEL
    assert all(r["cards"] for g in sent[-1][1]["results"].values() for r in g.values())
    assert opencode.used_today() == 8
    opencode.USAGE.write_text(json.dumps({"day": "2020-01-01", "cards": 500}))
    assert opencode.used_today() == 0  # a new day


def test_plan_limit_hands_in_what_was_read(fake, capsys):
    fake.setenv("FAKE_LIMIT", "3")
    sent = []
    assert work.run_read(lease_api(sent), "opencode", MODEL, None, 2) == 0
    rows = [r for g in sent[-1][1]["results"].values() for r in g.values()]
    assert len(rows) == 8 and sum("cards" in r for r in rows) == 3
    assert "usage limit reached" in capsys.readouterr().out


def test_plan_limit_before_the_first_card_gives_the_work_back(fake):
    fake.setenv("FAKE_LIMIT", "0")
    sent = []
    with pytest.raises(SystemExit, match="usage limit reached"):
        work.run_read(lease_api(sent), "opencode", MODEL, None, 2)
    assert sent[-1][0].endswith("/release")


def test_daily_limit_holds_over_runs(fake, tmp_path, capsys):
    sent = []
    fake.setattr(work, "saved_api", lambda: lease_api(sent))
    run = ["kartei", "run", "read", "--backend", "opencode", "--model", MODEL, "--max-cards", "50", "--per-day", "10"]
    fake.setattr("sys.argv", run)
    cli.main()
    assert "10 cards left" in capsys.readouterr().out and (tmp_path / "log").read_text() == "x" * 8
    leases = len(sent)
    cli.main()  # two are left, too few for a group with its hidden test
    assert "card limit reached (0 read)" in capsys.readouterr().out and len(sent) == leases
    b = opencode.OpenCode(MODEL, reader.PROMPT, per_day=8)
    with pytest.raises(opencode.LimitReached, match="daily limit"):
        import asyncio
        asyncio.run(b.ask("data:image/png;base64,AAAA"))


def test_needs_a_number_of_cards(fake):
    fake.setattr(work, "saved_api", lambda: None)
    fake.setattr("sys.argv", ["kartei", "run", "read", "--backend", "opencode", "--model", MODEL])
    with pytest.raises(SystemExit, match="--max-cards"):
        cli.main()


def test_answers():
    c = opencode.OpenCode(MODEL, reader.PROMPT)
    finish = {"type": "step_finish", "part": {"reason": "stop", "tokens": {"input": 5, "output": 7, "reasoning": 2, "cache": {"read": 1, "write": 3}}}}
    lines = lambda *e: "\n".join(map(json.dumps, e))
    assert c.answer(lines({"type": "text", "part": {"text": "{}"}}, finish)) == ("{}", [9, 9])
    with pytest.raises(ValueError, match="cut off"):
        c.answer(lines({"type": "step_finish", "part": {"reason": "length"}}))
    with pytest.raises(RuntimeError, match="used a tool"):
        c.answer(lines({"type": "tool_use", "part": {}}, finish))
    with pytest.raises(RuntimeError, match="no answer"):
        c.answer("", "boom")
    with pytest.raises(RuntimeError, match="slow down"):  # passes, so the run goes on
        c.answer(lines({"type": "error", "error": {"type": "provider.rate-limit", "message": "slow down"}}))
    assert c.limit is None
