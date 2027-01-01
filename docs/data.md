# The public data

Renewed every night:

- [`cards.csv`](https://nazis-verteilen.boredland.workers.dev/data/cards.csv): one row per card
- [`cards.jsonl.gz`](https://nazis-verteilen.boredland.workers.dev/data/cards.jsonl.gz): the same cards, with every single reading
- [`info.json`](https://nazis-verteilen.boredland.workers.dev/data/info.json): date and size

Licence: [CC0](https://creativecommons.org/publicdomain/zero/1.0/).

A card records a party membership. It does not say what a person did, and any value can be wrong.
Look at the scan before you draw conclusions about anyone.

## What is in it

Card fronts whose surname, first name, birth date and member number are all settled, from reels that
have had their final check. Images that still wait for a person are missing. So are reels with hidden
test cards, and images that turned out to show no card front. One image can show several cards, and one person can have several cards.

## Columns

| Column | Meaning |
|---|---|
| `reel`, `frame`, `card` | Microfilm reel, image on it, and position of the card on the image (1 = top) |
| `nachname`, `vorname` | Surname, first name |
| `geb_datum`, `geb_ort` | Birth date and place, as written |
| `beruf_stand` | Occupation |
| `nsdap_mitgl_nr`, `nsdap_mitgl_nr_alt` | Member number, and an older one that was struck out |
| `aufn_beantragt`, `aufn_eingetr` | Admission applied for, joined |
| `wohnort`, `strasse`, `hausnummer` | Town, street, house number |
| `ortsgr`, `gau` | Local group, region |
| `geb_datum_iso` | Birth date as year-month-day, as far as it is known |
| `..._status` | How sure the field is, see below |
| `flags` | Values that look implausible, such as `geb_datum:under_18_in_1945`. They are kept on purpose |
| `checked_by` | People who settled a field of this card |
| `reel_pdf`, `frame_tiff` | The scans at the US National Archives |
| `denazification_files` | Links to denazification files that are [probably about the same person](denazification.md) |
| `reichskulturkammer_files` | The same for files of the Reich Chamber of Culture, which are no denazification files |
| `denazification_files_offline` | Archive and signature of such files where the archive has no page to link to |
| `austritt` | Left, expelled, struck off or declared void. Begins with the printed word if it is not "Austritt" |
| `wiedereintritt` | Readmission applied for or granted |
| `wehrmacht` | Left for or returned from the Wehrmacht or Reichswehr, or membership suspended for it |
| `gestorben` | Died. † stands for a cross or a death rune |

Values are written as on the card, with its abbreviations and spelling. In the CSV, a value that a
spreadsheet would run as a formula has an apostrophe in front.

## Status

| Status | Meaning |
|---|---|
| `agreed` | Independent readers read the same |
| `agreed_one_person` | Two unrelated models read the same, but the project owner ran both. Only the owner may do this |
| `supported` | Readers differed; the order on film, an address book, the admission date, a list of places (also from Wikipedia), Ortsgruppen or Gaue, or how common an Ortsgruppe is decided |
| `arbitrated` | Readers differed; a stronger model agreed with one of them |
| `checked` | People decided, on the review page or through a correction from the viewer |
| `unreadable` | People could not read it |
| `disputed`, `single`, `doubtful`, `misplaced` | Not settled, so the value is empty. The JSON file has the readings |
| `empty` | Nobody saw anything written there |
| `unread` | Only for the last four columns: the card was read before we asked for them |

The four main fields are always settled or `unreadable`, or `empty` if nothing is written there. The other
fields are not read again when readers differ, so many of them are open.

The last four columns are notes, written freely and full of abbreviations. Two readings count as the same if they name
the same dates and numbers and the same kind of note (struck out, excluded, to or from the Wehrmacht, applied for or granted); the words around them may differ. `[struck out]` marks a note
that was crossed out, for example because an exit was declared void.

## Unchecked entries in the search

The viewer also searches the [Kern & Vanberg dataset](https://doi.org/10.7910/DVN/POLB8B) (CC0), so that people can be
found on reels we have not finished. A model read each of its cards once. These 12.4 million entries are shown apart from
our cards, are marked as unchecked, and disappear for an image once its cards are published here.

They are only leads. They are not in the download, do not count as a reading, and are never shown to readers.
Only how often an Ortsgruppe occurs in the whole dataset helps to choose between our readings
([grounding.md](grounding.md#common-ortsgruppen)).
All reels are included, also those with hidden test cards: their entries are public anyway, and a gap would give away
which reels hold the test cards.

`tools/kern_vanberg.mjs` makes the database from their R files.
