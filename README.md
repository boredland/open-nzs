# Address book texts

Plain text of historical German-language address books, used by
[open-nzs](https://github.com/boredland/open-nzs) to check names, streets and places.

- `index.csv` lists every book: title, year, how the text was made, and its source.
- `places.csv` lists the same books by place, with direct links, and villages a book probably covers. Search it at https://nazis-verteilen.boredland.workers.dev/books/
- The text is raw machine output. Expect errors, above all in Fraktur books.
- `note` marks books whose Fraktur the library misread throughout ("ftr." for "str."). Names
  with s, k or ch are often wrong there, so a missing name proves nothing.
- Very large books continue in `.part2.txt` and so on.
- From 1956 on, the list has only a few books.
- The folder `compgen/` is not our work. Volunteers of CompGen typed these entries: **CompGen - Verein für
  Computergenealogie**, address books of [Lübeck 1933](https://opendata.schleswig-holstein.de/data/compgen/luebeck1933.csv),
  [Lübeck 1939](https://opendata.schleswig-holstein.de/data/compgen/luebeck1939.csv) and
  [Kreis Eckernförde 1937](https://opendata.schleswig-holstein.de/data/compgen/kreiseckernfoerde1937.csv), licence
  [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). We changed them: only the lists of residents, one
  file per place, sorted by name, without places that have very few entries. These files have the same licence.
- The scans belong to the libraries named in `source`; please cite them.

How entries may be used as evidence: `docs/address-books.md` on the main branch.
