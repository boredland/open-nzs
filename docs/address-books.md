# Address books as supporting evidence

`catalog/address_books.csv` lists 11,834 online address books from
[GenWiki](https://wiki.genealogy.net/Kategorie:Online-Adressbuch), 2,353 of them from
1925-1945 and 835 more from 1946-1965. Rebuild it with `tools/find_address_books.py`. Scans are spread over many
libraries; GenWiki does not list all of them (UB Frankfurt's Frankfurt volumes, for
example, need to be added by hand).

Status: `tools/fetch_address_books.py` downloads what sites offer and their robots.txt allows:
full text from Goobi viewer sites, PDFs from SLUB Dresden and some towns. Nothing is matched yet.

Only text is published (branch `address-books`), never page images. DigiBib (CompGen) has the
most books but no text, and a bot check guards its page images, so we do not fetch from it.

## What a match may do

- **Settle a tie.** If readers disagree between Zwarg and Zwang, and the 1935 Halle book
  lists "Zwarg, Erich, Maler, Friedrichstr. 25", that supports Zwarg.
- **Order the work.** Values without any support are read again sooner.
- **Check places.** Streets and local groups can be compared with real street names.

Books from after 1945 count too: many people stayed at the same address, and far fewer
books survive from 1940-45. Search every year, then weigh the distance. A match within a
few years of the card is stronger than one from 1955. The same rare name in the same
street stays strong at any distance; name and town alone get weaker, since the war and
expulsion moved millions. For places that were no longer German after 1945, only
earlier books help. Street names were often changed in 1945 (Adolf-Hitler-Straße), so a
different street name is not evidence against a match.

## What it may not do

- **Never replace what the card says.** We transcribe cards. A match is stored beside the
  value as evidence, with book, year and page.
- **Never count as a reading.** Only people and models that looked at the card do.
- **Never count a missing entry against a card.** Books mostly list heads of household, so
  women, young people and lodgers are often absent, and many places had no book.
- **Rate common names low.** "Müller, Karl, Berlin" matches somebody in any book. Weight a
  match by how rare it is: name plus street plus occupation is strong, name alone is weak.

## Order of work

1. Structured entries already typed by volunteers (CompGen, about 14 million). Ask CompGen
   for a data export and its terms; do not scrape the site.
2. Books with downloadable full text, such as Berlin (ZLB, public domain).
3. Books with scans only: a later volunteer task, using the same coordinator.
