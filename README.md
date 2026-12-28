# Address book texts

Plain text of historical German-language address books, used by
[open-nzs](https://github.com/boredland/open-nzs) to check names, streets and places.

- `index.csv` lists every book: title, year, how the text was made, and its source.
- `places.csv` lists the same books by place, with direct links, and villages a book probably covers. Search it at https://nazis-verteilen.boredland.workers.dev/books/
- The text is raw machine output. Expect errors, above all in Fraktur books.
- `note` marks books whose Fraktur the library misread throughout ("ftr." for "str."). Names
  with s, k or ch are often wrong there, so a missing name proves nothing.
- Very large books continue in `.part2.txt` and so on.
- Books after 1955 are left out for now, because they may still be under copyright.
- The scans belong to the libraries named in `source`; please cite them.

How entries may be used as evidence: `docs/address-books.md` on the main branch.
