"""Fetch public name lists from an Arcinsys catalogue (Hessen, Niedersachsen, Bremen, ...), for `kartei files`.

    python tools/fetch_arcinsys.py arcinsys.hessen.de data/denazification/lists/hessen b5489 b5490

The last arguments are holdings (b...) or nodes of the tree (g...). It pages through the lists like a reader, one request
a second, and sends no names. It opens single entries only where the list cuts them off. Stop it whenever you like: the same
command goes on. It ends when the server refuses (401, 403).
"""

import html
import http.cookiejar
import json
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

host, folder, fonds = sys.argv[1], Path(sys.argv[2]), sys.argv[3:]
if not re.fullmatch(r"(www\.)?arcinsys\.[a-z-]+\.de", host):
    raise SystemExit("not the address of an Arcinsys catalogue")
folder.mkdir(parents=True, exist_ok=True)
if not (folder / "source.json").exists():
    (folder / "source.json").write_text(json.dumps({"system": "arcinsys", "host": host, "archive": f"Arcinsys {host.split('.')[-2].title()}"}))
B = f"https://{host}/arcinsys/"
db = sqlite3.connect(folder / "list.sqlite", timeout=60)
db.executescript("""create table if not exists nodes(id text primary key, fonds text, name text, walked int default 0, pages int, done int default 0);
create table if not exists rows(id text primary key, node text, page int, sig text, title text, fields text);
create table if not exists details(id text primary key, text text); create table if not exists state(done text);""")
jar = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
op.addheaders = [("User-Agent", "kartei-tools/0.1")]
last = 0
def get(p, **q):
    global last
    for n in range(8):
        time.sleep(max(0, last + 1 - time.time())); last = time.time()
        try:
            with op.open(B + p + "?" + urllib.parse.urlencode(q), timeout=60) as r: t = r.read().decode("utf-8", "replace")
            if "Es ist ein Fehler aufgetreten" not in t: return t
            why = "error page"
        except urllib.error.HTTPError as e:
            if e.code in (401, 403): sys.exit(f"refused: {e}")      # they don't want it: stop
            why = e
        except OSError as e: why = e
        print("again", p, q, why, flush=True); time.sleep(min(600, 15 * 2 ** n))
        if why == "error page" and n == 2: return None
    sys.exit("gives no answer")
text = lambda s: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()
def page(node, n):
    t = get("list.action", nodeid=node, page=n)
    if t is None: return None
    out = []
    for m in re.finditer(r'(?s)<tr id="h([a-z]\d+)" class="row-preview">(.*?)</tr>', t):
        f = {text(k).rstrip(": "): text(v) for k, v in re.findall(r"(?s)<b[^>]*>(.*?)</b>(.*?)</span>", m[2])}
        out.append((m[1], node, n, f.pop("Signatur", ""), f.get("Titel") or f.get("Personenname", ""), json.dumps(f, ensure_ascii=False)))
    db.executemany("insert or ignore into rows values(?,?,?,?,?,?)", out)
    return max([int(x) for x in re.findall(r"ajaxlistpaging\.action\?page=(\d+)", t)] + [1]), len(out)
def kids(tree):
    for k in tree:
        yield k["a_attr"]["data-aid"], text(k["text"])
        if isinstance(k.get("children"), list): yield from kids(k["children"])
for b in fonds:
    if db.execute("select 1 from nodes where fonds=?", (b,)).fetchone(): continue
    if b[0] == "g": db.execute("insert or ignore into nodes(id,fonds,name) values(?,?,?)", (b, b, "Arcinsys " + b)); db.commit(); continue
    d = get("detailAction.action", detailid=b) or ""
    title = text((re.findall(r"(?s)<title>(.*?)</title>", d) or [""])[0])
    # the fonds' own root is the last node linked from its page
    roots = [x for x in re.findall(r'showItemsList\.action\?nodeId=(g\d+)"[^>]*>Inhalt', d)]
    print(b, title, roots, flush=True)
    for r in roots[-1:]: db.execute("insert or ignore into nodes(id,fonds,name) values(?,?,?)", (r, b, title))
    db.commit()
while x := db.execute("select id,fonds,name from nodes where walked=0 order by fonds,rowid limit 1").fetchone():
    if "Arcinsys" in x[2]: jar.clear()        # the tree belongs to the session's first list
    p = page(x[0], 1); s = get("navigatorjson.action", suggestedgid=x[0], id="" if "Arcinsys" in x[2] else x[0])
    for i, name in kids(json.loads(s or "[]")): db.execute("insert or ignore into nodes(id,fonds,name) values(?,?,?)", (i, x[1], name))
    db.execute("update nodes set walked=1, done=1, pages=? where id=?", (p[0] if p and p[1] else 0, x[0])); db.commit()
print("counted:", db.execute("select count(*),sum(pages) from nodes").fetchone(), flush=True)


def lists():
    """Every page of every list; some files hold a series of their own, which is a list again."""
    while True:
        while x := db.execute("select id,done+1 from nodes where done<pages order by rowid limit 1").fetchone():
            p = page(*x)
            if p is None: print("skipped", x, flush=True)
            db.execute("update nodes set done=?, pages=max(pages,?) where id=?", (x[1], p[0] if p else 0, x[0])); db.commit()
        if not db.execute("""insert or ignore into nodes(id,fonds,name,walked,pages) select id,'series',title,1,1 from rows
                             where id like 's%' and json_extract(fields,'$.Beschreibungsmodell')='Stück-Serie'""").rowcount: return
        db.commit()


def cut_off(title, f):
    """Whether the list leaves out something about people that the entry's own page has."""
    whole = r"\d{1,2}\.\s?\d{1,2}\.\s?\d{4}|\d{4}-\d\d-\d\d"
    if f.get("Personenname") and re.fullmatch(whole, f.get("Geburtsdatum", "")) or re.search(rf"^Name, Vorname, Titel: .*Geburtsdatum: (?:{whole}|Wohnort)", title): return False
    return f.get("Enthält", "").endswith("...") or title.endswith("...") and bool(re.search(r"\bgeb\.|geboren|Name, Vorname|Personalb|Enthält:", title))


lists()
need = [i for i, t, f in db.execute("select id,title,fields from rows where id not in (select id from details)") if cut_off(t, json.loads(f))]
print("lists complete:", db.execute("select count(*) from rows").fetchone()[0], "entries,", len(need), "to open", flush=True)
for i in need:
    t = text(re.sub(r"(?s)<(script|style).*?</\1>", "", get("detailAction.action", detailid=i) or ""))
    db.execute("insert into details values(?,?)", (i, t.partition("Vollständige Signatur")[2].partition(" Repräsentationen ")[0])); db.commit()
db.execute("insert into state values(datetime())"); db.commit()
print("finished")
