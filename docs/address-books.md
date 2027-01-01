# Address books as supporting evidence

`catalog/address_books.csv` lists 11,834 online address books from
[GenWiki](https://wiki.genealogy.net/Kategorie:Online-Adressbuch), 2,353 of them from
1925-1945 and 835 more from 1946-1965. Rebuild it with `tools/find_address_books.py`. Books that
GenWiki does not list, or lists with a dead or unusable link, are in
`catalog/address_books_extra.csv`, which is kept by hand and never rebuilt.

`tools/fetch_address_books.py` reads both lists and downloads what sites offer and their robots.txt
allows. `tools/address_book_text.py` turns the downloads into text.

| Site | Region | What we take |
|---|---|---|
| Martin-Opitz-Bibliothek | Silesia, East Prussia, Pomerania, Sudetenland | OCR text by page |
| WLB Stuttgart, GWLB Hannover | Stuttgart; Hannover, Hildesheim, Einbeck, Stade | OCR text by page |
| Goobi sites (ZLB Berlin, Kassel, Kiel, Saarland, HU Berlin and others) | | OCR text in one file |
| Silesian, Opole and Koszalin digital libraries | Silesia, Pomerania | PDF |
| SLUB Dresden, UB Freiburg, archives of Göttingen and Brno | Saxony, Baden, Göttingen, Brno | PDF |
| Internet Archive | Danzig, Königsberg, Stettin, Stolp, Breslau, Elbing, Schwäbisch Gmünd | PDF |
| Duisburg, ULB Darmstadt, Wroclaw University, Liberec, Karlovy Vary | | page scans |
| opus4.kobv.de (Brandenburg state library) | Potsdam, Cottbus, Frankfurt (Oder) and districts | PDF |

Books that a person downloads in the browser, for example Wien, Frankfurt and Karlsruhe 1938, go into
`data/address_books/von-hand/`. They are read first.

Many PDFs carry a text layer in which Fraktur was read as roman type ("ftrafee"). Such pages are
read again with Tesseract.

Since 2026-12-29 Tesseract first uses `german_print` of UB Mannheim, and `deu` and `frk` only where it is
unsure; the surest result counts. On 26 random pages this found 2 % more real words than `frk` and `deu`
alone. `german_print` by itself would be worse: it reads roman type badly.
`text` in `index.csv` says which models a book was read with.

Later the same day reading moved to a graphics card (`tools/address_book_gpu.py`, Kraken with the same
model). `tools/address_book_layout.py` first finds columns and lines; Tesseract often mixed up the columns
and lost the dash that stands for "same surname". On 104 random pages the new way found this many
more real words: 7 % on pages that Tesseract read well, two to three times as many on its worst
5 %. Dashes at least doubled. Pages with a low score keep Tesseract's text, mostly advertisements. All
scans are read again this way; books done so far have `kraken by page` in `index.csv`.

Since 29 December the cards calculate with half precision and in larger batches. On 60 pages of a Dresden book an
MI50 went from 3,000 to 5,000 pages an hour (`--batch 256`), with 99.97 % the same text. Several cards may read at the
same time, also slow ones: each book is locked by the program that reads it. The locks lie beside the output folder.

Some libraries' own texts are poor ("Audolf.-MMtt" in Lyck 1938, whose print is clear). Where page images are at hand, a book marked
`"again": true` in `index.jsonl` is read once more, after all others.

The Brandenburg library marks its books "in copyright". Since January 2027 we publish their text all the same, but not the
scans: in our view, plain lists of names and addresses are hardly protected. The same goes for the books from 1956 to 1965.

`tools/address_book_text.py data/address_books data/address_book_text_private --private` reads books marked
`"private": true` in `index.jsonl` into a folder that is not published.

The address book of Nürnberg 1938 comes from FamilySearch. Its [terms of use](https://www.familysearch.org/en/legal/terms)
do not allow putting its content on other sites without permission. So we decided not to publish the text and use it
only on this computer, in that folder.

**Left alone** (checked in December 2026):

- *Bot check:* DigiBib, Wien (Lehmann), Frankfurt, Hamburg, Bremen, Bonn and Aachen, Mannheim, Karlsruhe,
  Heidelberg, Münster, Halle, Rostock, Braunschweig, Detmold, Calw, dilibri (Koblenz, Kaiserslautern),
  zeitpunkt.nrw, Greifswald (scans of Stettin), Strasbourg, Deutsche Digitale Bibliothek, Litoměřice,
  and the digital libraries of Danzig, Elbing, Thorn, Hirschberg, Grünberg, Posen, Stettin and
  Lower Silesia.
- *robots.txt forbids the files:* ThULB Jena (Erfurt, Weimar, Gera and others), Deutsches Museum, Heilbronn,
  Bielefeld, Fulda, Paderborn, Olpe, Wiesbaden (scans and PDFs).
- *Not reachable from here:* Düsseldorf, Köln, Lübeck. Worth another try.

Only text is published (branch `address-books`), never page images. The Jewish address books of Berlin
(1929-31) are left out: they do not help to check party cards. DigiBib (CompGen) has the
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

## First trial (27 December 2026)

Cards from our 304 test images with an address in a town for which we had a usable book of
1930-45: only 6 people. Each was looked up by similar surname, first name, street and house
number, then compared with the card itself.

| Outcome | People |
|---|---|
| Name, street and number all match; for one it settled a disputed surname, for another swapped names | 3 |
| Found by eye: same name and trade, but another house number or street | 2 |
| Not found | 1 |

- **For one of the two found by eye, both models had misread the street,** and only the book
  shows the right one. So search by name first, and never require the street to match.
- **Chance matches:** the same names at random real addresses matched with first name in 9 of
  5,160 tries (0.2%), and by similar surname alone in 307 (6%). Only the full match is evidence.
- **Berlin:** of about a dozen people, the 1925 and 1926 books confirmed none in full; for one,
  a namesake lived at the same address. The books are too early and the text too poor.
- **Badly read books still help:** one match came from a book with misread Fraktur, because the
  comparison tolerates wrong letters.

Six people are far too few for a rate. Repeat this with more cards before anything relies on it.

## Second trial (27 December 2026)

2,000 random images (2,458 people) read by GLM-5.3-Flash and Qwen4 35B, looked up by name first
in books of 1930-45. 133 people (5%) lived in a town with a book, 96 of them in Berlin.

| Best match | People | Same search with shuffled surnames |
|---|---|---|
| Name, street and number | 19 | 1.5 |
| Name and street | 14 | 9.0 |
| Name and trade | 13 | 7.0 |

- **Judged by eye, 22 of the 133 (17%) are the right person or household:** 14 of the 19 full
  matches and 8 of the 27 weaker ones. The wrong full matches were mostly common names, or a
  first name found in a street name ("Friedrich" in "Friedrichstraße").
- **Disputed surnames:** the two models disagreed on 67 of the 133. For 8 of these a match looked
  right, and the card agreed with the book all 8 times. In 2 of the 8, both models were wrong.
- **So:** a full match may support one reading of a disputed surname, after excluding common
  names and first names inside street names. Weaker matches are only hints for a person.
- **The later Berlin books matter most.** In the first trial 1925 and 1926 confirmed nobody there.
- The eye check was done by the assistant (Claude) that wrote the search, not by an independent person.

## In the judge

`kartei books` turns the texts into one local file (1,289 books from 1920 to 1955: 118 million entries, 11.4 GB).

- `kartei judge --books FILE` looks up disputed surnames. If exactly one of the surnames that
  were read has a full match (first name, street, house number) and is not common in that book,
  the field gets the status `supported`, with the book, year and image as evidence. The frame
  then needs no further reader, provided the other main fields agree. All other matches are
  stored as `hints` and decide nothing.
- `kartei label --books FILE` shows matches on training cards, never on test cards, because
  they would give the surname away.

**Whose entry is it?** Books print a surname once and then only dashes. Lines also begin with the rest of an
address ("Straße 5"), and recognition loses dashes, so `kartei books` checks each first word:

- If a first name follows, it is a surname. The first names come from the books themselves: words after the
  dash in at least 15 books, about 2,000 with short and misread forms.
- Otherwise it must fit alphabetically between the surnames around it.
- A first name that fits neither way stands behind a lost dash and keeps the surname above.

Compared on 28 December 2026 with the same 357 books:

| | Before | After |
|---|---|---|
| Surnames that do not fit the alphabet around them, our text recognition | 29% | 11% |
| The same, text from libraries | 27% | 10% |
| Finished cards with an address match (of 846) | 20 | 28 |
| Two-model cards with an address match (of 1,782) | 22 | 31 |
| Address matches with another person's surname (of 846 and 1,782) | 0 and 1 | 0 and 2 |

Entries fell from 48.7 to 35.2 million; a sample of the dropped lines was mostly unreadable text and pieces of addresses.

Measured on 2,295 frames read by two models: 7 of about 1,190 disputed surnames were backed, all
7 matching the card. With surnames swapped at random there were 0 matches in 1,660 tries. Only 2
more frames were finished, since other main fields were often disputed too. The rules were tuned
on mostly the same cards, so check them again on new ones.

### The Reichs-Telefonbuch

The volumes of 1932, 1934, 1935 and 1938 list everybody in Germany who had a telephone, by town. `phone.py` splits
them into towns, so that they also help where no address book survives:

- The running head of a page names its first and last town. A heading only has to be told apart from the towns between.
- The register in volume 1 lists the towns with an exchange and the villages that belong to them. A line that ends
  with such a village ("Ackermann, Karl, Gärtnerei, Löbejün") counts for the village.
- An unreadable heading shows by its hours of service or because the alphabet starts over. The villages at the line
  ends then decide the town. If they do not, those people are left out.
- First names and streets are often shortened ("Zumbach, Rich., Holzm.Str. 22"). The search allows for that in all books.

Measured on 29 December 2026 with 1,782 cards read by two models. The new file also has some newer and re-read
address books, so the gain is not from the phone book alone:

| | Before | After |
|---|---|---|
| Cards with a book for their town | 656 | 1,366 |
| Cards with an address match | 36 | 49 |
| Disputed surnames settled (of 1,030) | 7 | 10 |
| Address matches with another person's surname (8,910 tries) | 7 | 7 |

Where a line ends with a village from the register, the town fits in about 80%. Most of the rest looked right too in a
small sample: streets that share a village's name, or villages the register text lost. Few members had a telephone, so a
missing entry says nothing.

### All books read again, and the 1920s

Measured on 1 January 2027 with the same 1,782 cards, after nearly all books were read on graphics cards:

| | 1930-1955, older texts | 1930-1955, read again | 1920-1955, read again |
|---|---|---|---|
| Cards with a book for their town | 1,366 | 1,283 | 1,372 |
| Cards with an address match | 49 | 75 | 77 |
| Disputed surnames settled (of 1,030) | 10 | 13 | 13 |
| Address matches with another person's surname (8,910 tries) | 7 | 6 | 6 |

- **Most of the gain comes from reading again.** The 235 books from the 1920s add 61 towns and two address matches: the
  last index without them has 75 matches and a book for 1,369 cards.
- **Phone books keep the libraries' text.** `phone.py` is fitted to it: with the Kraken text of the twelve volumes of the
  Reichs-Telefonbuch it lost about 40 % of the towns (middle column). `tools/book_index_texts.py data/address-books-branch OUT` (a full clone, not a shallow one) makes a folder for
  `kartei books --texts` with the older text of these volumes and links to all others. The last column was built that way.

### Books that may not be published

`kartei books --private FOLDER` adds texts that must stay on this computer. The judge sends its results to the server,
so for these books they name only title, year and page, never the printed line.

## Order of work

1. Structured entries already typed by volunteers (CompGen, about 14 million). Use them only
   as evidence for cards, from an export or files that a person downloaded; do not scrape the site
   and do not redistribute the original files.
   Exception: Lübeck 1933 and 1939 and Kreis Eckernförde 1937, which CompGen gave to the open data portal of
   Schleswig-Holstein under CC BY-SA 4.0. They are in `compgen/` on the branch `address-books`, with credit and licence.
2. Books with downloadable full text, such as Berlin (ZLB, public domain).
3. Books with scans only: a later volunteer task, using the same coordinator.
