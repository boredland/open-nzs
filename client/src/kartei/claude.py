"""Read cards with the Claude Code that is installed and signed in on this machine.

Each card is one `claude -p` call without any tools, settings or files, so text on a
card cannot make it do anything. It is meant for spare capacity: a person starts it,
with a fixed number of cards, and it stops as soon as the plan's limit comes near.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import tempfile

LIMIT_WORDS = ("hit your", "usage limit", "limit reached", "rate limit")


class LimitReached(Exception):
    """The plan's limit is near or reached; no more cards should be sent."""


def check_login(allow_api_key: bool) -> str:
    """Make sure reading uses the plan, not a paid API key by accident."""
    if not shutil.which("claude"):
        raise SystemExit("Claude Code is not installed")
    r = subprocess.run(["claude", "auth", "status"], capture_output=True, text=True, timeout=60)
    try:
        status = json.loads(r.stdout)
    except ValueError:
        raise SystemExit("could not read `claude auth status`; please update Claude Code") from None
    if not status.get("loggedIn"):
        raise SystemExit("sign in to Claude Code first: claude auth login")
    method = status.get("authMethod", "unknown")
    if method != "claude.ai" and not allow_api_key:
        raise SystemExit(
            f"Claude Code is using '{method}' ({status.get('apiKeySource') or status.get('apiProvider')}), "
            "not a Claude subscription login, so each card may cost money.\n"
            "Sign in with your plan, or add --allow-api-key if that is what you want.")
    return method


class ClaudeCode:
    concurrency = 2

    def __init__(self, model: str, prompt: str):
        self.model, self.prompt = model, prompt
        self.limit: str | None = None

    async def ask(self, image_url: str, text: str = "Read this image.") -> tuple[str, list[int]]:
        if self.limit:
            raise LimitReached(self.limit)
        message = {"type": "user", "message": {"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                         "data": image_url.split(",", 1)[1]}},
            {"type": "text", "text": text}]}}
        with tempfile.TemporaryDirectory(prefix="kartei-") as empty:
            p = await asyncio.create_subprocess_exec(
                "claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                "--model", self.model, "--system-prompt", self.prompt, "--effort", "low", "--tools", "",
                "--safe-mode", "--strict-mcp-config", "--no-session-persistence",
                cwd=empty, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                out, err = await asyncio.wait_for(p.communicate(json.dumps(message).encode() + b"\n"), 300)
            except BaseException:
                if p.returncode is None:
                    p.kill()
                    await p.wait()
                raise
        return self.answer(out.decode(), err.decode())

    def answer(self, out: str, err: str = "") -> tuple[str, list[int]]:
        result = None
        for line in out.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("type") == "result":
                result = event
            elif event.get("type") == "rate_limit_event":
                # "allowed_warning" comes before the limit: the rest is left for the person's own work.
                if (event.get("rate_limit_info") or {}).get("status", "allowed") != "allowed":
                    self.limit = "the plan's usage limit is near"
            elif event.get("subtype") == "api_retry" and event.get("error") in ("rate_limit", "billing_error"):
                self.limit = "the plan's usage limit is reached"
        if result is None:
            raise RuntimeError(f"no answer from claude: {err.strip()[-200:]}")
        text = result.get("result") or ""
        if result.get("is_error"):
            if any(w in text.lower() for w in LIMIT_WORDS):
                self.limit = text[:200]
            if self.limit:
                raise LimitReached(self.limit)
            raise RuntimeError(text[:200])
        used = [m for m in result.get("modelUsage") or {} if not m.startswith(self.model)]
        if used and self.model not in (result.get("modelUsage") or {}):
            raise RuntimeError(f"answered by {used[0]} instead of {self.model}")
        u = result.get("usage") or {}
        return text, [sum(u.get(k) or 0 for k in (
            "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")), u.get("output_tokens") or 0]
