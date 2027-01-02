"""Taking work from the coordinator and handing it in."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from multiprocessing import get_context
from pathlib import Path

import pypdfium2

from . import imaging, reader
from .nara import USER_AGENT, HttpRangeFile, reel_url

CONFIG = Path(os.environ.get("KARTEI_CONFIG", Path.home() / ".config" / "kartei" / "config.json"))
CLIENT = "kartei/0.1.0"
FETCH = 4  # groups whose scans are fetched at the same time


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class Api:
    def __init__(self, server: str, token: str = ""):
        self.server, self.token = server.rstrip("/"), token

    def __call__(self, path: str, body: dict | None = None):
        req = urllib.request.Request(
            self.server + path,
            None if body is None else json.dumps(body).encode(),
            {"Content-Type": "application/json", "User-Agent": CLIENT, "Authorization": f"Bearer {self.token}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                data = json.loads(raw)
                message = data.get("error") or data.get("message") or str(e)
            except ValueError:
                message = str(e)
            raise ApiError(e.code, message) from None


def saved_api() -> Api:
    if not CONFIG.exists():
        raise SystemExit("sign in first: kartei login --server <address> --agree-cc0")
    c = json.loads(CONFIG.read_text())
    return Api(c["server"], c["token"])


def login(server: str, dev_handle: str | None) -> None:
    api = Api(server)
    if dev_handle:
        got = api("/auth/dev", {"handle": dev_handle, "agree_cc0": True})
    else:
        start = api("/auth/start", {"agree_cc0": True})
        print(f"open {start['url']} and enter the code {start['user_code']}", flush=True)
        wait = start.get("interval") or 5
        while True:
            time.sleep(wait)
            got = api("/auth/finish", {"device_code": start["device_code"], "agree_cc0": True})
            if "token" in got:
                break
            if got.get("waiting") == "slow_down":
                wait += 5
            elif got.get("waiting") != "authorization_pending":
                raise SystemExit(f"sign-in failed: {got.get('waiting')}")
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(CONFIG, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"server": server, "handle": got["handle"], "token": got["token"]}, f)
    print(f"signed in as {got['handle']}")


@contextmanager
def held(api: Api, lease: dict):
    """Keep a lease alive while working; give it back if the work fails."""
    stop = threading.Event()

    def beat():
        while not stop.wait(300):
            try:
                api(f"/api/lease/{lease['lease']}/heartbeat", {})
            except Exception as e:  # try again at the next beat
                print(f"  heartbeat failed: {e}")

    threading.Thread(target=beat, daemon=True).start()
    try:
        yield
    except BaseException:
        try:
            api(f"/api/lease/{lease['lease']}/release", {})
        except Exception:
            pass  # it runs out by itself
        raise
    finally:
        stop.set()


# --- prep ---------------------------------------------------------------------


def _analyse(job: tuple[str, int, int]) -> list:
    path, first, step = job
    import cv2

    cv2.setNumThreads(1)
    pdf = pypdfium2.PdfDocument(path)
    out = []
    for n in range(first, len(pdf) + 1, step):
        f = imaging.analyse(imaging.render(pdf, n, imaging.DETECT_DPI))
        out.append((n, [f.kind, list(f.crop)] + ([f.hand] if f.kind == "front" else [])))
    return out


def prepare(reel: str, workers: int) -> dict:
    with tempfile.TemporaryDirectory(prefix="kartei-") as tmp:
        path, digest, size = Path(tmp) / "reel.pdf", hashlib.sha256(), 0
        req = urllib.request.Request(reel_url(reel), headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=120) as r, path.open("wb") as f:
            want = int(r.headers.get("Content-Length") or 0)
            while chunk := r.read(1 << 20):
                f.write(chunk)
                digest.update(chunk)
                size += len(chunk)
        if want and size != want:
            raise OSError(f"download incomplete: {size} of {want} bytes")
        pages = len(pypdfium2.PdfDocument(path))
        with ProcessPoolExecutor(workers) as pool:
            parts = pool.map(_analyse, [(str(path), i + 1, workers) for i in range(workers)])
            frames = [f for _, f in sorted(x for part in parts for x in part)]
    return {"client": CLIENT, "pages": pages, "bytes": size, "sha256": digest.hexdigest(), "frames": frames}


def run_prep(api: Api, workers: int) -> bool:
    lease = take(api, {"kind": "prep"})
    if not lease:
        return False
    reel = lease["items"][0]["reel"]
    print(f"preparing {reel}", flush=True)
    with held(api, lease):
        t = time.time()
        result = prepare(reel, workers)
        api(f"/api/lease/{lease['lease']}/submit", result)
    fronts = sum(f[0] == "front" for f in result["frames"])
    print(f"  handed in: {result['pages']} frames, {fronts} with cards, {time.time() - t:.0f}s")
    return True


# --- read ---------------------------------------------------------------------


def take(api: Api, want: dict) -> dict | None:
    try:
        return api("/api/lease", want)
    except ApiError as e:
        if e.status in (404, 429):
            print(e)
            return None
        raise


def crops(item: dict) -> list:
    """Fetch the frames of one group straight from NARA."""
    pdf = pypdfium2.PdfDocument(HttpRangeFile(reel_url(item["reel"])))
    return [(f["frame"], imaging.crop(imaging.render(pdf, f["frame"], imaging.READ_DPI), f["crop"]))
            for f in item["frames"]]


def _crops(item: dict) -> list:  # by name, so that another process can find it
    try:
        return crops(item)
    except urllib.error.HTTPError as e:  # holds an open connection, so it cannot go back to this process
        raise OSError(f"{item['reel']}: {e}") from None


def fetch_all(items: list[dict]) -> dict:
    """The cards of all groups by (group, frame). Most of the time goes into waiting for the
    archive, so a few groups are fetched side by side; processes, because pdfium is
    not thread safe, and new ones, because a copy of this one may hang (the heartbeat is a thread)."""
    with ProcessPoolExecutor(min(FETCH, len(items)), get_context("spawn")) as pool:
        return {(i["id"], n): img for i, found in zip(items, pool.map(_crops, items)) for n, img in found}


def groups_within(images: int) -> int:
    """How many groups to ask for so that, with the hidden tests added, at most
    `images` images come back."""
    return max((g for g in range(1, 13) if 4 * (g + max(1, int(g / 6 + 0.5))) <= images), default=0)


def run_read(api: Api, kind: str, model: str, base_url: str | None, groups: int,
             per_day: int | None = None) -> int:
    """Take one lease and read it. Returns the number of images, or 0 to stop."""
    backend = reader.make_backend(kind, model, base_url, per_day)  # settings must be right before taking work
    lease = take(api, {"kind": "read", "model": model, "batch": kind == "doubleword", "groups": groups})
    if not lease:
        return 0
    with held(api, lease):
        images = fetch_all(lease["items"])
        print(f"reading {len(images)} card images in {len(lease['items'])} groups", flush=True)
        results: dict = {}
        limit = lambda: getattr(getattr(backend, "client", None), "limit", None)
        for _ in range(2):  # failed frames get one more try
            todo = [(k, lambda img=img: img) for k, img in images.items() if "cards" not in results.get(k, {})]
            if not todo or limit():
                break
            backend = backend or reader.make_backend(kind, model, base_url, per_day)
            asyncio.run(reader.read_all(backend, None, todo, lambda r: results.__setitem__((r["reel"], r["frame"]), r)))
            backend = backend if kind in ("claude", "opencode") else None  # network clients are closed after use
        answer: dict = {}
        for (gid, n), r in results.items():
            answer.setdefault(gid, {})[n] = {"cards": r["cards"], "notes": True} if "cards" in r else {"error": r["error"]}
        failed = sum("cards" not in r for r in results.values())
        if limit() and failed == len(results):
            raise SystemExit(f"stopped before reading anything: {limit()}")
        if failed == len(results):
            raise RuntimeError(f"every card failed: {next(iter(results.values()))['error']}")
        api(f"/api/lease/{lease['lease']}/submit",
            {"client": CLIENT, "prompt": reader.PROMPT_VERSION, "results": answer})
    print(f"  handed in: {len(results) - failed} read, {failed} failed")
    if limit():
        print(f"  stopped: {limit()}. Unread cards go back into the pool.")
        return 0
    return len(results)


# --- agents and people reading by themselves ------------------------------------


def next_folder(api: Api, model: str, groups: int, root: Path) -> None:
    import cv2

    lease = take(api, {"kind": "read", "model": model, "groups": groups})
    if not lease:
        return
    with held(api, lease):
        folder = root / lease["lease"]
        folder.mkdir(parents=True)
        answers = {}
        for item in lease["items"]:
            for n, img in crops(item):
                name = f"{item['id']}-{n}.png"
                cv2.imwrite(str(folder / name), img)
                answers[name] = None
        (folder / "lease.json").write_text(json.dumps(lease))
        (folder / "answers.json").write_text(json.dumps(answers, indent=1))
    until = time.strftime("%H:%M", time.localtime(lease["expires_at"] / 1000))
    print(f"{len(answers)} images in {folder}\n"
          f"Reserved until {until}; extend with: kartei extend {folder}\n\n{reader.PROMPT}\n\n"
          f'In {folder / "answers.json"} replace each null with {{"cards": [...]}}. '
          f"Then run: kartei submit {folder}")


def submit_folder(api: Api, folder: Path) -> None:
    lease = json.loads((folder / "lease.json").read_text())
    answers = json.loads((folder / "answers.json").read_text())
    missing = [k for k, v in answers.items() if v is None]
    if missing:
        raise SystemExit(f"{len(missing)} images have no answer yet, e.g. {missing[0]}")
    results: dict = {}
    for item in lease["items"]:
        for f in item["frames"]:
            answer = answers[f"{item['id']}-{f['frame']}.png"]
            cards = reader.parse(json.dumps(answer))
            results.setdefault(item["id"], {})[f["frame"]] = {"cards": cards, "notes": True}
    api(f"/api/lease/{lease['lease']}/submit", {"client": CLIENT, "prompt": "self", "results": results})
    print("handed in, thank you")
