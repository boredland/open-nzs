"""Access to the NARA scans: reel URLs and range-request PDF reading."""

from __future__ import annotations

import io
import re
import time
import urllib.error
import urllib.request
from collections import OrderedDict

BASE = "https://nara-nsdap.s3.us-east-2.amazonaws.com"  # the public bucket of the US National Archives; its catalog site asks programs to stay out
USER_AGENT = "kartei-client/0.1"
REEL_RE = re.compile(r"A3340-MF(?:KL|OK)-[A-Z]+[0-9]+(?:[A-Z]|%60)?")  # %60: one real reel name ends in a backtick


def reel_url(reel: str) -> str:
    if not REEL_RE.fullmatch(reel):
        raise ValueError(f"not a reel id: {reel!r}")
    return f"{BASE}/{reel.rsplit('-', 1)[0]}/{reel}/{reel}.pdf"


def tiff_url(reel: str, frame: int) -> str:
    return reel_url(reel).removesuffix(".pdf") + f"-{frame:05d}.tif"


class HttpRangeFile(io.RawIOBase):
    """Seekable read-only file over HTTP ranges, so a client can read a few
    frames without downloading the whole reel (50-360 MB)."""

    def __init__(self, url: str, block: int = 1 << 16, max_blocks: int = 512):
        self.url, self.block, self.max_blocks = url, block, max_blocks
        self.fetched = 0
        self._pos = 0
        self._cache: OrderedDict[int, bytes] = OrderedDict()
        self.size = self._probe()

    def _get(self, start: int, end: int):
        req = urllib.request.Request(
            self.url, headers={"Range": f"bytes={start}-{end}", "User-Agent": USER_AGENT}
        )
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    if r.status != 206:
                        raise OSError(f"server ignored the range request ({r.status})")
                    return r.read(), r.headers["Content-Range"]
            except urllib.error.HTTPError as e:
                if e.code not in (429, 500, 502, 503, 504) or attempt == 3:
                    raise
            except (urllib.error.URLError, TimeoutError):
                if attempt == 3:
                    raise
            time.sleep(2**attempt)
        raise AssertionError("unreachable")

    def _probe(self) -> int:
        return int(self._get(0, 0)[1].rsplit("/", 1)[1])

    def _block(self, i: int) -> bytes:
        if i in self._cache:
            self._cache.move_to_end(i)
            return self._cache[i]
        start = i * self.block
        data, _ = self._get(start, min(start + self.block, self.size) - 1)
        self.fetched += len(data)
        self._cache[i] = data
        if len(self._cache) > self.max_blocks:
            self._cache.popitem(last=False)
        return data

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self._pos

    def seek(self, offset, whence=io.SEEK_SET):
        self._pos = {0: 0, 1: self._pos, 2: self.size}[whence] + offset
        return self._pos

    def readinto(self, buf):
        want = min(len(buf), self.size - self._pos)
        if want <= 0:
            return 0
        done = 0
        while done < want:
            i, off = divmod(self._pos, self.block)
            part = self._block(i)[off : off + want - done]
            buf[done : done + len(part)] = part
            done += len(part)
            self._pos += len(part)
        return done
