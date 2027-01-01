"""Read cards with the OpenCode that is installed here and signed in to an OpenCode Go plan.

Each card is one `opencode run` in an empty folder, without tools and without the person's own
settings or instructions, so text on a card cannot make it do anything. It is meant for spare
capacity: a person gives the number of cards, a daily limit holds over all runs, and it stops when
the plan's limit is reached.
"""

from __future__ import annotations

import asyncio
import base64
import fcntl
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from .claude import LimitReached

PLAN = "opencode-go/"  # other providers in OpenCode bill every card
PER_DAY = 300
TIMEOUT = 300
USAGE = Path(os.environ.get("KARTEI_CONFIG", Path.home() / ".config" / "kartei" / "config.json")).parent / "opencode-usage.json"
# Errors that the next card would meet too. "provider.rate-limit" is not one: it passes.
FINAL = {"provider.go-limit", "provider.go-access", "provider.budget-limit", "provider.model-budget-limit",
         "provider.quota", "provider.auth", "provider.no-route"}


def check_login(model: str) -> None:
    """Make sure reading uses the plan, not a provider that costs money by the card."""
    if not model.startswith(PLAN):
        raise SystemExit(f"--backend opencode only uses the OpenCode Go plan: give the model as {PLAN}<name>")
    if not shutil.which("opencode"):
        raise SystemExit("OpenCode is not installed")
    r = subprocess.run(["opencode", "auth", "list"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    if "OpenCode Go" not in r.stdout:
        raise SystemExit("sign in to OpenCode Go first: opencode auth login")


def used_today(add: int = 0) -> int:
    """Cards sent today, over all runs on this computer; `add` counts more."""
    USAGE.parent.mkdir(parents=True, exist_ok=True)
    with USAGE.open("a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        text, today = f.read(), time.strftime("%Y-%m-%d")
        saved = json.loads(text) if text else {}
        n = saved["cards"] if saved.get("day") == today else 0
        if add:
            n += add
            f.truncate(0)
            f.write(json.dumps({"day": today, "cards": n}))
        return n


def shut_off(settings: Path) -> dict[str, str]:
    """The environment for OpenCode without anything personal: no own settings, and no instructions, for which it
    would otherwise fall back to those of Claude Code in the home folder."""
    own = ("OPENCODE_CONFIG", "OPENCODE_CONFIG_DIR", "OPENCODE_CONFIG_CONTENT")
    return {k: v for k, v in os.environ.items() if k not in own} | {
        "XDG_CONFIG_HOME": str(settings), "OPENCODE_DISABLE_CLAUDE_CODE": "1"}


class OpenCode:
    concurrency = 4

    def __init__(self, model: str, prompt: str, per_day: int = PER_DAY):
        self.model, self.prompt, self.per_day = model, prompt, per_day
        self.limit: str | None = None

    async def ask(self, image_url: str, text: str = "Read this image.") -> tuple[str, list[int]]:
        if not self.limit and used_today() >= self.per_day:
            self.limit = f"the daily limit of {self.per_day} cards is reached"
        if self.limit:
            raise LimitReached(self.limit)
        used_today(add=1)
        with tempfile.TemporaryDirectory(prefix="kartei-") as tmp:
            folder, settings = Path(tmp) / "card", Path(tmp) / "settings"
            folder.mkdir()
            settings.mkdir()
            (folder / "card.png").write_bytes(base64.b64decode(image_url.split(",", 1)[1]))
            (folder / "opencode.json").write_text(json.dumps({"agent": {"card": {
                "mode": "primary", "prompt": self.prompt, "tools": {"*": False}, "permission": {"*": "deny"}}}}))
            p = await asyncio.create_subprocess_exec(
                "opencode", "run", "--standalone", "--agent", "card", "--archived", "--format", "json",
                "--model", self.model, "--file", "card.png", text,
                cwd=folder, env=shut_off(settings), start_new_session=True,
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                out, err = await asyncio.wait_for(p.communicate(), TIMEOUT)
            except BaseException:
                if p.returncode is None:
                    os.killpg(p.pid, signal.SIGKILL)  # with the private server it started
                    await p.wait()
                raise
        return self.answer(out.decode(), err.decode())

    def answer(self, out: str, err: str = "") -> tuple[str, list[int]]:
        text, tokens, done = "", [0, 0], False
        for line in out.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            kind, part = event.get("type"), event.get("part") or {}
            if kind == "error":
                e = event.get("error") or {}
                message = str(e.get("message") or e)[:200]
                if e.get("type") in FINAL:
                    self.limit = message
                    raise LimitReached(message)
                raise RuntimeError(message)
            if kind == "tool_use":
                raise RuntimeError("the model used a tool, which it must not have")
            if kind == "text":
                text = part.get("text") or ""
            elif kind == "step_finish":
                if part.get("reason") == "length":
                    raise ValueError("answer was cut off")
                t, done = part.get("tokens") or {}, True
                cache = t.get("cache") or {}
                tokens[0] += (t.get("input") or 0) + (cache.get("read") or 0) + (cache.get("write") or 0)
                tokens[1] += (t.get("output") or 0) + (t.get("reasoning") or 0)
        if not done:
            raise RuntimeError(f"no answer from opencode: {err.strip()[-200:]}")
        return text, tokens
