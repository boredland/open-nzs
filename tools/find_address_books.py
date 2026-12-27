"""List online address books from GenWiki's category, through its MediaWiki API.

Usage: python tools/find_address_books.py catalog/address_books.csv
"""

import csv
import json
import re
import sys
import time
import urllib.parse
import urllib.request

API = "https://wiki.genealogy.net/api.php"
CATEGORY = "Kategorie:Online-Adressbuch"


def call(params: dict) -> dict:
    url = API + "?" + urllib.parse.urlencode(params | {"format": "json", "formatversion": 2, "maxlag": 5})
    req = urllib.request.Request(url, headers={"User-Agent": "kartei-tools/0.1"})
    for attempt in range(4):
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.load(r)
        if "error" not in data:
            return data
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(data["error"])


def query(params: dict):
    """Follow the API's own paging, one request at a time."""
    more: dict = {}
    while True:
        data = call(params | more)
        yield data
        if "continue" not in data:
            return
        more = data["continue"]
        time.sleep(0.3)


def years(title: str) -> tuple[int, int] | None:
    m = re.search(r"\b(1[5-9]\d\d)(?:\s*[/-]\s*(\d{2,4}))?", title)
    if not m:
        return None
    first = int(m[1])
    last = int(m[1][: 4 - len(m[2])] + m[2]) if m[2] else first
    return first, max(first, last)


def main():
    pages: dict[str, set[str]] = {}
    for data in query({"action": "query", "generator": "categorymembers", "gcmtitle": CATEGORY,
                       "gcmlimit": 500, "gcmnamespace": 0, "prop": "extlinks", "ellimit": 500}):
        for p in data.get("query", {}).get("pages", []):
            pages.setdefault(p["title"], set()).update(
                x["url"] for x in p.get("extlinks", [])
                if x["url"].startswith("http") and "ticket.genealogy.net" not in x["url"])
    with open(sys.argv[1], "w", newline="") as f:
        out = csv.writer(f)
        out.writerow(["title", "first_year", "last_year", "links"])
        for title in sorted(pages):
            y = years(title) or ("", "")
            out.writerow([title, *y, " ".join(sorted(pages[title]))])
    print(len(pages), "books")


if __name__ == "__main__":
    main()
