import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest
from kartei import reader

ANSWER = '{"cards": [{"nachname": "Zwarg", "geb_datum": "1.1.29", "junk": "x"}, {}]}'


def completion(body):
    return {"id": "c", "object": "chat.completion", "created": 0, "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": ANSWER}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}


@pytest.fixture
def api():
    """Fake provider with the direct and the batch API; records what it was sent."""
    log = {"direct": [], "batched": [], "batches": [], "paths": []}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, data, kind="application/json"):
            data = data if isinstance(data, bytes) else json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def batch(self):
            n = len(log["batched"])
            return {"id": "b1", "object": "batch", "endpoint": "/v1/chat/completions",
                    "input_file_id": "in", "output_file_id": "out", "completion_window": "24h",
                    "created_at": 0, "status": "completed",
                    "request_counts": {"total": n, "completed": n, "failed": 0}}

        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            log["paths"].append(self.path)
            if self.path.endswith("/chat/completions"):
                log["direct"].append(json.loads(raw))
                self.reply(completion(log["direct"][-1]))
            elif self.path.endswith("/files"):
                log["batched"] += [json.loads(x) for x in raw.splitlines() if x.startswith(b'{"custom_id"')]
                self.reply({"id": "in", "object": "file", "bytes": 1, "created_at": 0,
                            "filename": "f", "purpose": "batch", "status": "processed"})
            else:
                log["batches"].append(json.loads(raw))
                self.reply(self.batch())

        def do_GET(self):
            if "/files/" in self.path:
                self.reply(b"\n".join(json.dumps({
                    "id": r["custom_id"], "custom_id": r["custom_id"], "error": None,
                    "response": {"status_code": 200, "body": completion(r["body"])},
                }).encode() for r in log["batched"]), "application/jsonl")
            else:
                self.reply(self.batch())

    server = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1", log
    server.shutdown()


def run(backend, n=3):
    rows = []
    img = np.full((40, 60), 255, np.uint8)
    asyncio.run(reader.read_all(backend, "R", [(i, lambda: img) for i in range(1, n + 1)], rows.append))
    return sorted(rows, key=lambda r: r["frame"])


def check(rows):
    assert [r["frame"] for r in rows] == [1, 2, 3]
    for r in rows:
        assert "error" not in r, r
        assert r["cards"] == [{"nachname": "Zwarg", "geb_datum": "1.1.29"}]
        assert r["flags"] == [{"geb_datum": "under_18_in_1945"}]


def test_local_backend(api):
    url, log = api
    check(run(reader.make_backend("local", "qwen-test", url)))
    assert len(log["direct"]) == 3


def test_doubleword_uses_the_24h_batch_tier(api, monkeypatch):
    url, log = api
    monkeypatch.setenv("DOUBLEWORD_API_KEY", "sk-secret")
    backend = reader.make_backend("doubleword", "Qwen/Qwen4-35B-A3B-FP8", url)
    backend.client._batch_window_seconds = 0.2
    backend.client._poll_interval_seconds = 0.1
    rows = run(backend)
    check(rows)
    assert not log["direct"] and not any("responses" in p for p in log["paths"])
    assert [b["completion_window"] for b in log["batches"]] == ["24h"]
    assert len(log["batched"]) == 3
    assert log["batched"][0]["body"]["reasoning_effort"] == "none"
    assert "sk-secret" not in json.dumps(rows)


def test_families():
    assert reader.family("google/gemma-4-31B-it") == reader.family("gemini-3.1-flash-lite")
    assert reader.family("Qwen/Qwen4-35B-A3B-FP8") == "qwen"
    assert reader.family("kurrent-transcriber-1b") == reader.family("LightOnOCR-3-1B")
    assert reader.family("moonshotai/Kimi-K3.1-Pro") == "moonshot"
    with pytest.raises(ValueError):
        reader.family("mystery-7b")


def test_costly_reasoning_is_off(monkeypatch):
    pytest.importorskip("autobatcher")
    monkeypatch.setenv("DOUBLEWORD_API_KEY", "x")
    for model in ("moonshotai/Kimi-K3.1-Pro", "deepseek-ai/DeepSeek-V4.1-Flash-1214"):
        assert reader.make_backend("doubleword", model).options["reasoning_effort"] == "none"


@pytest.mark.parametrize("bad", ["", "sorry", '{"cards": "x"}', '{"cards": [1]}', '{"cards": [{'])
def test_bad_answers_are_errors(bad):
    with pytest.raises(ValueError):
        reader.parse(bad)


def test_empty_frame_and_thinking():
    assert reader.parse('<think>{"cards": 1}</think>```json\n{"cards": []}\n```') == []
