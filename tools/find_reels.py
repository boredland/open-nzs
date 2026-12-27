"""Build catalog/reels.csv: known reel names plus gaps in the numbering that exist.

The NARA catalogue API throttles full listings (it answers 200 with an HTML page),
so this only probes names missing from the known list, with one tiny range request each.
Usage: python tools/find_reels.py known_names.txt catalog/reels.csv
"""

import csv
import re
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "client" / "src"))
from kartei.nara import USER_AGENT, reel_url  # noqa: E402


def probe(reel: str) -> int | None:
    """Size in bytes, None if the reel does not exist. Raises on anything unclear."""
    req = urllib.request.Request(reel_url(reel), headers={"Range": "bytes=0-4", "User-Agent": USER_AGENT})
    for attempt in range(3):
        time.sleep(0.2 + attempt * 3)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                if r.status == 206 and r.read() == b"%PDF-":
                    return int(r.headers["Content-Range"].rsplit("/", 1)[1])
                if "html" in r.headers.get("Content-Type", ""):
                    return None  # the site's fallback page: no such object
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
    raise RuntimeError(f"no clear answer for {reel}")


def main():
    known = set(Path(sys.argv[1]).read_text().split())
    groups = defaultdict(set)
    for name in known:
        if m := re.fullmatch(r"(.*-[A-Z]+)(\d{4})", name):  # a few names are irregular
            groups[m[1]].add(int(m[2]))
    gaps = [f"{p}{n:04d}" for p, ns in sorted(groups.items())
            for n in range(1, max(ns) + 4) if n not in ns]
    # Controls: known reels must be found, or a block would look like "no such reel".
    controls = sorted(known)[:: max(1, len(known) // 12)]
    with ThreadPoolExecutor(3) as pool:
        if not all(pool.map(probe, controls)):
            sys.exit("known reels are not reachable; probably blocked, try later")
        found = {r: s for r, s in zip(gaps, pool.map(probe, gaps)) if s}
        if not all(pool.map(probe, controls)):
            sys.exit("known reels stopped answering during the run; result discarded")
    with open(sys.argv[2], "w", newline="") as f:
        out = csv.writer(f)
        out.writerow(["reel", "source"])
        out.writerows((r, "nzs" if r in known else "probe") for r in sorted(known | found.keys()))
    print(f"known {len(known)}, gaps probed {len(gaps)}, found {len(found)}, total {len(known) + len(found)}")


if __name__ == "__main__":
    main()
