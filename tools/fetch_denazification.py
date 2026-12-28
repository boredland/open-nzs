"""Fetch the finding aid entries on denazification, and on the Reichskulturkammer, from the Deutsche Digitale Bibliothek.

Usage: python tools/fetch_denazification.py data/denazification

API version 2 is open without a key and its metadata is CC0. One request at a time, with pauses
as long as the server worked; takes about half an hour. Run it again to go on after an interruption.
"""
import gzip
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
here = Path(sys.argv[1])
B = "https://api.deutsche-digitale-bibliothek.de/2/search/index/search/select?"
QUERY = '(Spruchkammer* OR Entnazifizierung* OR "politische Säuberung")'


def ask(**query):
    for i in range(8):
        try:
            r = urllib.request.Request(B + urllib.parse.urlencode(query) + "&wt=json", headers={"User-Agent": "kartei-tools/0.1", "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(r, timeout=120) as answer:
                data = answer.read()
                return json.loads(gzip.decompress(data) if answer.headers.get("Content-Encoding") == "gzip" else data)
        except Exception as e:
            print("retry", i, type(e).__name__, e, flush=True)
            time.sleep(5 * 2**i)
    raise SystemExit("gave up; run it again later")


SOURCES = {
    "nrw": (QUERY, "Landesarchiv Nordrhein-Westfalen"),
    "bw": (QUERY, "Landesarchiv Baden-Württemberg"),
    "sh": (QUERY, "Landesarchiv Schleswig-Holstein"),
    "bb": (QUERY, "Brandenburgisches Landeshauptarchiv"),
    "be": (QUERY, "Landesarchiv Berlin"),
    "rkk": ('"R 9361-V"', "Bundesarchiv"),  # files of the Reichskulturkammer, no denazification files
}
for name, (query, provider) in SOURCES.items():
    folder = here / name
    folder.mkdir(parents=True, exist_ok=True)
    mark = folder / "cursor.json"
    s = json.loads(mark.read_text()) if mark.exists() else {"cursor": "*", "n": 0, "rows": 0, "done": False}
    while not s["done"]:
        t = time.time()
        r = ask(q=f'{query} AND provider_fct:"{provider}" AND apd_level_of_description:(htype_034 OR htype_035)',
                rows=5000, sort="id asc", cursorMark=s["cursor"], fl="id,label,view,digitalisat,metadata_rights")
        docs, total = r["response"]["docs"], r["response"]["numFound"]
        if docs:
            (folder / f"{s['n']:05d}.json.gz").write_bytes(gzip.compress(json.dumps(docs, ensure_ascii=False).encode()))
        s = {"cursor": r["nextCursorMark"], "n": s["n"] + 1, "rows": s["rows"] + len(docs), "total": total,
             "done": not docs or r["nextCursorMark"] == s["cursor"]}
        mark.write_text(json.dumps(s))
        if s["n"] % 20 == 1:
            print(name, s["rows"], "of", total, flush=True)
        time.sleep(max(0.5, time.time() - t))
print("done")
