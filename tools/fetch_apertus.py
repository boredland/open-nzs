"""Fetch a public name list from APERTUS, the catalogue of the state archives of Rheinland-Pfalz, for `kartei files`.

    python tools/fetch_apertus.py "R 18" "" data/denazification/lists/speyer
    python tools/fetch_apertus.py 856 01,02 data/denazification/lists/koblenz

Arguments: the holding, the classes of its finding aid to start with (empty: none), the folder. It walks the finding aid and
opens each file for the birth date, one request a second, and sends no names. Never run two at a time: the server mixes up answers
to simultaneous requests, so every answer is checked by its number. Stop it whenever you like: the same command goes on.
"""

import html
import json
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HOLD, classes, folder = sys.argv[1], sys.argv[2], Path(sys.argv[3])
folder.mkdir(parents=True, exist_ok=True)
if not (folder / "source.json").exists():
    (folder / "source.json").write_text(json.dumps({"system": "apertus", "holding": HOLD, "archive": "Landesarchivverwaltung Rheinland-Pfalz"}))
db = sqlite3.connect(folder / "list.sqlite", timeout=60)
db.executescript("""create table if not exists klass(id text, start int, done int default 0, primary key(id,start));
create table if not exists files(id text primary key, klass text, sig text, title text, body text);
create table if not exists state(done text);""")
db.executemany("insert or ignore into klass(id,start) values(?,0)", [(k,) for k in classes.split(",")]); db.commit()
last = 0
def post(p, **d):
    global last
    for n in range(8):
        time.sleep(max(0, last + 1 - time.time())); last = time.time()
        try:
            b = urllib.request.urlopen(urllib.request.Request("https://apertus.rlp.de/" + p, urllib.parse.urlencode(d).encode(), {"User-Agent": "kartei-tools/0.1"}), timeout=60).read()
            try: t = b.decode()
            except UnicodeDecodeError: t = b.decode("cp1252", "replace")
            if t.strip(): return t
            why = "empty"
        except urllib.error.HTTPError as e:
            if e.code in (401, 403): sys.exit(f"refused: {e}")
            why = e
        except OSError as e: why = e
        print("again", p, d, why, flush=True)
        if why == "empty" and n == 2: return ""
        time.sleep(min(600, 15 * 2 ** n))
    sys.exit("gives no answer")
while x := db.execute("select id,start from klass where done=0 order by id,start limit 1").fetchone():
    t = post("queryFind.php", Bestand=HOLD, Zusatz="", Filter=x[0], Start=x[1], CHECKBOX="hide")
    for k, s in re.findall(r'data-klass=([\d.]+)(?: data-start="?(\d+))?', t): db.execute("insert or ignore into klass(id,start) values(?,?)", (k, int(s or 0)))
    for n in re.findall(r'<ul class=.Klass.(?![^>]*data-klass)[^>]*data-start="?(\d+)', t): db.execute("insert or ignore into klass(id,start) values(?,?)", (x[0], int(n)))
    db.executemany("insert or ignore into files(id,klass,sig,title) values(?,?,?,?)", [(a, x[0], b.strip(), html.unescape(c)) for a, b, c in
        re.findall(r"(?s)<li id=\"([0-9a-f-]{36})\".*?>(Nr\. [^<]*)</span>.*?pointer'[^>]*>(.*?)</span>", t)])
    db.execute("update klass set done=1 where id=? and start=?", x); db.commit()
print("listed:", db.execute("select count(*) from files").fetchone(), flush=True)
def right(body, sig):
    x = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(body))); a, b = re.search(r"Bestand (.+?) Nummer (\d+)", x), re.search(r"Nr\. (\d+)", sig)
    return bool(a and b and a[1].startswith(HOLD) and int(a[2]) == int(b[1]))
while x := db.execute("select id,sig from files where body is null limit 1").fetchone():
    for n in range(4):
        t = post("vz_php.php", GUID=x[0], FLAG=1).split("Position in der Klassifikation")[0]
        if right(t, x[1]): break
        print("another file came back", x, flush=True)
    else: t = "wrong"                   # look at these by hand afterwards
    db.execute("update files set body=? where id=?", (t, x[0])); db.commit()
db.execute("insert into state values(datetime())"); db.commit()
print("finished:", db.execute("select count(*),count(body) from files").fetchone())
