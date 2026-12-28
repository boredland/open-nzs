"""List the published address books by place, with links to the text and to the library.

Usage: python tools/address_book_places.py data/address-books-branch [names of villages, one a line]

Writes places.csv next to index.csv; the page /books/ of the website reads it. Within a place, the edition
nearest 1938 comes first. Large books have several text files, with a space between the links.

With a list of village names, it also looks for the villages a book covers: their names stand alone on a line,
above words such as "Bürgermeister" or "Einwohnerzahl". Books listed before keep what was found then;
delete places.csv to search all of them again.
"""

import csv
import re
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from urllib.parse import quote

# The full name of the branch, because the release tag is called address-books too
TEXTS = "https://raw.githubusercontent.com/boredland/open-nzs/refs/heads/address-books/"
FIELDS = ("place", "year", "title", "characters", "text", "note", "source", "villages")


HEAD = re.compile(r"\W{0,4}(?:(?:Land|Markt|Stadt)?[Gg]emeinde|Dorf|Stadt|Ort|Amt|Gutsbezirk)?\s*((?:[A-ZÄÖÜ][a-zäöüß]+[- ]?){1,3}?)"
                  r"(?:\s*(?:bei|b\.|\(|an|am|i\.)\s.{0,25})?\W{0,3}")
ABOUT = re.compile(r"Bürgermeister|inwohner|Gemeinde|Haushaltung|Postamt|Poststation|Pfarr|Amtsbezirk|Schulze|Fläche|Bahnstation|Gendarmerie|Standesamt", re.I)
SURE = re.compile(r"Einw\b|Einwohnerzahl|Entf\.? ?v|Amtsbez|Gemeindevorst|Ag\. ", re.I)
PERSON = re.compile(r"([A-ZÄÖÜ][a-zäöüß]+)[, ]+(?:Anna|August|Emil|Ernst|Franz|Friedrich|Georg|Hans|Heinrich|Hermann|Johann|Josef|Karl|Maria|Marie|Martha|Max|Otto|Paul|Richard|Robert|Wilhelm)\b")
# Words and names that are also villages, but stand alone on a line for other reasons
NO_VILLAGE = set("""allee alter andere anhang august bade bahn baum berge bergstrasse bernhard birken bischof buch burg buro deutsch dorf eich elsa erben ernst
firma frieda friedrich gast georgen gesch graben gross grosse haus hausen heinrichs hermann hessen hof hofe hohen holland hosen hotel hubert
hutten inhaber jakob johannis kaiser kirch kirche klein kleine kloster kohler kolonie konig konrad kreis kreisstadt kreuz land lang leit
links lorenz lowen ludwig margareth maria mark markt martin marx mina moritz muhl muhlen neubau neuen nieder norden ober olga osten oswald
paul peter platz rechts reichen rein ring rosen saal saale sachsen schaden scheune schmidt schneiderin schulen schuppen schwarz schweinbraten
seidel seite siedlung sonntag stadt stadte stein steinhaus stoll strasse strassen suden tage teil theresia unter urban valentin wald wasser
westen wiesen wilhelm wilhelmine witwe wurttemberg""".split())


def plain(s: str) -> str:
    s = s.lower().replace("ß", "ss").translate(str.maketrans("äöü", "aou"))
    return re.sub(r"[^a-z ]", " ", s).strip()


def villages(files: list[Path], names: dict[str, str]) -> list[str]:
    """Villages with a part of their own in a book."""
    alone, headed, people = Counter(), Counter(), Counter()
    for file in files:
        lines = [x.strip() for x in file.read_text(errors="replace").splitlines() if x.strip()]
        for i, line in enumerate(lines):
            if m := PERSON.match(line):
                people[plain(m[1])] += 1
            if len(line) < 60 and (m := HEAD.fullmatch(line)) and (n := plain(m[1])) in names:
                alone[n] += 1
                headed[n] += len(ABOUT.findall(" ".join(lines[i + 1 : i + 16]))) > 1 or bool(SURE.search(" ".join(lines[i + 1 : i + 5])))
    sure = {n for n in alone if headed[n] and people[n] <= 5 * headed[n] + alone[n]}
    weak = {n for n in alone if alone[n] >= 3 and people[n] <= alone[n]} - sure
    # One or two such lines happen in any book. Page headings alone count only where villages are plentiful.
    found = sure | weak if len(sure) >= 5 and len(weak) <= 2 * len(sure) else sure if len(sure) >= 2 else set()
    return sorted(names[n] for n in found)


def _villages(job) -> str:
    return "; ".join(villages(*job))


def rows(folder: Path, names: list[str] = ()) -> list[dict]:
    out, files = [], {}
    for r in csv.DictReader((folder / "index.csv").open()):
        first = folder / r["file"]
        if not first.exists():
            continue
        parts = sorted(first.parent.glob(f"{first.stem}.part*.txt"), key=lambda p: int(p.stem.rsplit("part", 1)[1]))
        out.append({"place": re.split(r"/", r["title"])[0].strip(), "year": r["year"], "title": r["title"], "characters": r["characters"],
                    "text": " ".join(TEXTS + quote(str(p.relative_to(folder))) for p in (first, *parts)),
                    "note": r["note"], "source": r["source"], "villages": ""})
        files[out[-1]["text"]] = [first, *parts]
    old = folder / "places.csv"
    known = {(r["text"], r["characters"]): r["villages"] for r in csv.DictReader(old.open()) if r.get("villages") is not None} if old.exists() else {}
    own = {plain(re.split(r"[(,]", r["place"])[0]) for r in out}  # places with a book of their own are found by its title
    names = {k: n for n in names if len(k := plain(n)) > 3 and k not in own | NO_VILLAGE}
    todo = []
    for r in out:
        if (k := (r["text"], r["characters"])) in known:
            r["villages"] = known[k]
        elif names and re.search(r"/(Adress|Einwohner)buch \d", r["title"]) and r["place"] not in ("Berlin", "Wien", "Hamburg", "Deutsches Reich"):
            todo.append(r)
    with ProcessPoolExecutor(6) as pool:
        for r, found in zip(todo, pool.map(_villages, [(files[r["text"]], names) for r in todo])):
            r["villages"] = found
    return sorted(out, key=lambda r: (r["place"].casefold(), abs(int(r["year"]) - 1938), r["title"]))


def main():
    folder = Path(sys.argv[1])
    found = rows(folder, Path(sys.argv[2]).read_text().splitlines() if len(sys.argv) > 2 else ())
    with (folder / "places.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(found)


if __name__ == "__main__":
    main()
