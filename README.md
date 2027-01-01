# open-nzs

A volunteer effort to improve the open transcription of the NSDAP membership
card index (NARA microfilm A3340, about 5,440 reels and 16 million frames) and to
publish it as open data and searchable DjVu files.

**Take part: https://nazis-verteilen.boredland.workers.dev**

Status: just starting. One test reel is read, more follow.

## Idea

- Volunteers take small tasks: preparing scans, reading cards with a local model,
  an API key or a coding agent, or building DjVu files.
- Nobody sees earlier readings. A value counts as agreed only when independent
  readers, using different model families, arrive at it separately.
- [Kern & Vanberg's CC0 dataset](https://doi.org/10.7910/DVN/POLB8B) serves as one
  of those readings.
- Implausible values are flagged for another reading, never deleted. Example: a
  birth year after 1927 (under 18 in 1945) is probably a misread digit.

## Layout

- `client/`: Python package `kartei`: scan access, cropping, frame classification,
  field comparison rules, card reader
- `coordinator/`: Cloudflare Worker that hands out work and collects results
- `catalog/reels.csv`: all 5,443 known reels
- `catalog/address_books.csv`, `catalog/address_books_extra.csv`: online address books, for checking names and places
  (rules in `docs/address-books.md`)
- `tools/`: maintenance scripts
- `website/`: the public pages: start page with progress, and the page for reading cards in the browser
- `docs/data.md`: the published data and its columns
- `docs/grounding.md`: which other evidence may settle disagreements, and how
- `docs/model.md`: plan for training and releasing a small card-reading model

## Development

```bash
cd client
uv sync
uv run pytest -n auto
```

### Run the whole thing locally

```bash
cd coordinator && npm install
printf 'ADMIN_TOKEN=%s\nDEV_LOGIN=1\n' "$(openssl rand -hex 24)" > .dev.vars
npm run dev                      # http://127.0.0.1:8790, test accounts without GitHub
npm test                         # in another terminal

cd ../client
export KARTEI_ADMIN_TOKEN=...    # the same token
uv run kartei judge --server http://127.0.0.1:8790 --add-reels A3340-MFKL-H0165 --push-gold --folder ../gold

# as a volunteer, in another terminal
uv run kartei login --server http://127.0.0.1:8790 --agree-cc0 --dev anna
uv run kartei run prep --once
uv run kartei run read --once --backend local --model <vision model>
```

A second volunteer needs another account and another kind of model; set `KARTEI_CONFIG`
to a different file for each. Never set `DEV_LOGIN` on a public server: it lets anyone
sign in under any name.

### Read some cards

```bash
# local server (llama.cpp, vLLM, Ollama)
uv run kartei read A3340-MFOK-Z0097 200-216 --model <vision model>

# Doubleword, 24-hour batch prices, through autobatcher
export DOUBLEWORD_API_KEY=...
uv run --extra doubleword kartei read A3340-MFOK-Z0097 200-216 \
  --backend doubleword --model Qwen/Qwen4-35B-A3B-FP8
```

Add `--dry-run` to prepare the images without sending anything. Keep a batch run
open until it finishes: results still in flight are lost if it stops.

### Typed and handwritten cards

Preparing a reel also rates every card front from 0 (typed) to 1 (handwritten). From 0.2
an image counts as handwritten, so a typed card with one handwritten entry usually does
too. Work groups never mix the two:

- **Typed:** any accepted model may read them.
- **Handwritten:** strong models (`client/src/kartei/strong.json`) get them first. Weaker
  ones only get those that need more than two readings.

On 259 test images, 2 of 160 handwritten ones were rated typed, and 13 of 99 typed ones
handwritten. The limit was chosen on these same images, and a model supplied the
typed/handwritten labels, so expect somewhat worse results on new reels. To retrain,
see `tools/train_script.py`.

### Use spare Claude plan capacity

```bash
uv run kartei run read --backend claude --model claude-opus-5-6 --max-cards 50
```

This runs your own, unmodified Claude Code once per card image, without tools, settings
or access to files. Disputed cards come first. It stops at `--max-cards` or when your
plan's limit comes near, and uses the same limits as your normal work.

- Start it yourself for a limited number of cards. Anthropic's plan limits assume
  [ordinary, individual usage](https://code.claude.com/docs/en/legal-and-compliance), so do
  not leave it running around the clock, and never share an account.
- If Claude Code is set up with an API key, the command refuses to run, because cards
  could then cost money. `--allow-api-key` overrides this.

### Use an OpenCode Go plan

```bash
uv run kartei run read --backend opencode --model opencode-go/qwen4-max --max-cards 50
```

This runs your own OpenCode once per card image, in an empty folder, without tools and without
your settings or instructions. It stops at `--max-cards`, at 300 cards a day over all runs
(`--per-day` changes that), or when your plan's limit is reached. A card that fails is tried once
more: that counts for the day, but not for `--max-cards`.

- Only models that start with `opencode-go/` are accepted; other providers in OpenCode bill every card.
- If "Extra Usage" is turned on in the OpenCode Console, cards beyond the plan's limit cost money, and the
  command cannot see that.
- Handwritten cards go to models in `client/src/kartei/strong.json` first. `qwen4-max` is not in it yet, so it
  gets typed cards, and handwritten ones only as a third voice.
- Nobody reads the same card twice, not even with another model, so a second reading has to come from another person.
  The one exception is the project owner (`OWNER` in `coordinator/wrangler.toml`), with a model of another family.
  Fields that rest on this alone are published as `agreed_one_person`.
- When the instructions for reading grow, `POST /admin/again` with `{"family": "anthropic", "before": <time in ms>, "limit": 2000}`
  has the owner's readings from before that time made once more. It only takes groups nobody else has read yet, and the old
  reading stays on record until the new one is accepted.

### Check cards by hand

```bash
cd client
uv run kartei sample --reels ../catalog/reels.csv --count 300 --folder ../gold
uv run kartei label --folder ../gold     # opens the page in your browser
uv run kartei score --folder ../gold     # accuracy of each model, per field
```

`gold/` holds hidden test cards: never commit or train on it. The page shows no model
suggestions for name, birth date and member number, so those scores stay fair. For training data, use a
second folder: `kartei sample --purpose train --avoid ../gold --folder ../training ...`,
then `kartei export-training`.

### The public review page

Images that still have open fields after all readings go to `/review/`, where signed-in people answer one
question at a time. The judge puts them there and collects the answers:

```bash
export KARTEI_ADMIN_TOKEN=...
uv run --extra books kartei judge --server ... --folder ../gold --books ../data/books.sqlite \
  --review ../data/review-online --trusted NAME
```

An answer counts once two people have given the same one; if they differ, another person is asked, up to
five. People named after `--trusted` decide alone. Reels with test cards never appear there. Questions and
answers are kept in the `--review` folder in the same form as for `kartei review` below.

### The viewer

`/view/` searches the finished cards and leafs through all reels. pdf.js draws the scans from the National
Archives' [public bucket](https://nara-nsdap.s3.us-east-2.amazonaws.com/); `/scan/REEL/BLOCKS` passes the
needed 64 KB pieces through, because the bucket does not let pages of other sites read it. The search is a copy
of the public download in a D1 database, brought up to date by `backup --publish`. Bookmarks and notes stay in
the visitor's browser.

Signed-in visitors can correct any field of a published card. The judge turns each suggestion into a question on
the review page, where nobody is told which value is the old one. Once two people agree (or one `--trusted`
person decides), only that field changes, in the viewer at once and in the download the next night.

### Deploy

```bash
cd coordinator
npx wrangler r2 bucket create open-nzs-results   # once
npx wrangler secret put ADMIN_TOKEN              # once; the judge uses the same value
npx wrangler deploy                              # pages and coordinator together
```

`GITHUB_CLIENT_ID` in `wrangler.toml` belongs to a GitHub OAuth app with device flow enabled. For another site,
create your own. Without it, visitors can look at cards but not sign in.

### Is everything running?

[`/health`](https://nazis-verteilen.boredland.workers.dev/health) answers 200 if the judge is in touch, no work waits too long
and last night's backup worked. Otherwise it answers 503 and says what is wrong.

### Backup and public download

```bash
export KARTEI_ADMIN_TOKEN=...
uv run kartei backup --server ... --folder ../data/backup --publish ../gold
uv run kartei restore --server ... --folder ../data/backup       # into an empty coordinator only
```

`backup` copies all tables and every new file. It keeps 30 days and then one copy a month. Sign-in tokens are
not included, so after a restore people sign in again. The test cards are not on the server: after a restore, run
`kartei judge --push-gold`, and keep your own copy of `gold/`.

With `--publish` it also renews the [public files](docs/data.md). Reels in the given test folder stay out.

### Use address books as evidence

```bash
git worktree add ../data/address-books-branch address-books
uv run --extra books kartei books --texts ../data/address-books-branch --out ../data/books.sqlite
uv run --extra books kartei judge --server ... --books ../data/books.sqlite
uv run --extra books kartei label --folder ../training --books ../data/books.sqlite
```

Add `--private FOLDER` for texts that may not be published: their lines stay on this computer.

To find the books for one place, use [the address book page](https://nazis-verteilen.boredland.workers.dev/books/) or `places.csv` on
that branch. `tools/publish_address_books.sh data/address-books-branch` publishes new books and renews the list.

### Use a list of places as evidence

Made from the recognised text of two books, one file a page (see [grounding.md](docs/grounding.md#list-of-places)).
It decides between similar readings of a place, also on cards that were finished before.

```bash
uv run --extra books kartei places --ortsbuch ../data/lexicon/mueller --register ../data/lexicon/gemeinden --out ../data/places.txt
uv run --extra books kartei judge --server ... --books ../data/books.sqlite --places ../data/places.txt
uv run --extra books kartei backup --server ... --folder ../data/backup --publish ../gold --places ../data/places.txt
```

For Ortsgruppen, add `--groups` to the last two: how often each name occurs in the
[Kern & Vanberg dataset](https://doi.org/10.7910/DVN/POLB8B), from the columns `tools/rdata_columns.c` takes out of it.

```bash
uv run --extra books kartei groups --columns ../data/kern-vanberg --out ../data/groups.tsv
```

`--listed` adds printed Ortsgruppen, one a line: name, Kreis and Gau with tabs between
([grounding.md](docs/grounding.md#printed-ortsgruppen)). Ours covers the seven Austrian Gaue and the Sudetenland.

`--wiki` adds the places of German Wikipedia, which are asked last ([grounding.md](docs/grounding.md#places-in-wikipedia)).
The folder needs the tables `geo_tags`, `page` and `redirect` from [dumps.wikimedia.org](https://dumps.wikimedia.org/dewiki/latest/):

```bash
uv run --extra books kartei wiki-places --dumps FOLDER --out ../data/wiki-places.txt
```

### Link to denazification files

See [denazification.md](docs/denazification.md).

```bash
python tools/fetch_denazification.py data/denazification      # about half an hour; can be resumed
cd client && uv run --extra books kartei files --entries ../data/denazification --out ../data/denazification.sqlite
```

Then add `--files ../data/denazification.sqlite` to `kartei judge` and `kartei backup`.

### Settling the fields on which models disagree

`kartei review` asks only for the open main fields (surname, first name, birth date, member
number), one at a time, with the card enlarged and the values that were read to choose from:

```bash
uv run --extra books kartei review-build --folder ../data/review --test ../gold \
  --readings ../data/film/readings.jsonl --images ../data/film/images --books ../data/books.sqlite
uv run kartei review --folder ../data/review     # opens the page in your browser
```

Keys: `1`-`9` choose a value, `E` type another, `U` unreadable, `0` nothing written there,
`B` back, `N` next without an answer (that question comes again at the end). To correct a mistake on any other image, finished ones included, type its number
under "Open image" and click the wrong field below the card. Each answer is saved at once in `answers/`, together with the values that were
shown, so it can be used for training. Reels with test cards are refused, because suggestions
for these fields are shown.

To hand the answers to the coordinator (needs `KARTEI_ADMIN_TOKEN`), as often as you like:

```bash
uv run --extra books kartei review-submit --server ... --by NAME --folder ../data/review --books ../data/books.sqlite
```

Only images with every question answered are sent. Fields are marked `checked` with that name, or
`unreadable`. Images that the coordinator had already finished are corrected. If you change an
answer later, hand the answers in again: only what changed is sent. Finished images of a reel can
be corrected once its final check is done.

Every answer also makes the order on film clearer. Waiting images that this decides are finished
by the same command, without a person.

Afterwards, run `review-build` again with `--server ...`. The page then asks exactly what the
coordinator still has open, plus the few finished images whose readings no longer clearly agree.
Answers stay, and an image you have started gets any question that was missing.

A stronger model can take over some of the questions: put its readings of the open images into
`arbiter.jsonl` in the review folder. Rules and results: "A stronger model as arbiter" in
`docs/grounding.md`.

To turn the answers into training data, alone or together with fully checked cards:

```bash
uv run kartei export-training ../training ../data/review --test ../gold --out ../data/training-export
```

What a match may and may not decide: `docs/address-books.md`.

## Sources

- **Membership cards:** [US National Archives](https://catalog.archives.gov/id/12044361), microfilm A3340.
- **Kern & Vanberg:** Holger Kern and Georg Vanberg, [The Nazi Party Membership Dataset](https://doi.org/10.7910/DVN/POLB8B), Harvard Dataverse, 2026, [CC0](https://creativecommons.org/publicdomain/zero/1.0/).
- **Address books:** scans from more than 50 libraries, archives and collections. Most come from SLUB Dresden, DigiBib of the genealogy society CompGen, Martin-Opitz-Bibliothek Herne, findbuch.at, the Silesian Digital Library and Zentral- und Landesbibliothek Berlin. We found many of them through [GenWiki](https://wiki.genealogy.net/Kategorie:Online-Adressbuch). [Every published text with its source](https://github.com/boredland/open-nzs/blob/address-books/index.csv)
- **Typed address books:** Lübeck 1933 and 1939 and Kreis Eckernförde 1937, typed by volunteers of [CompGen - Verein für Computergenealogie](https://opendata.schleswig-holstein.de/), [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). We publish them in a changed form, under the same licence.
- **A book we only use here:** Nürnberg 1938 from [FamilySearch](https://www.familysearch.org/ark:/61903/3:1:3Q9M-C9R1-W8HZ). It helps to decide as well, but we do not publish its text.
- **Reich telephone directory:** 1932, 1934, 1935 and 1938, [university library of Humboldt-Universität zu Berlin](https://www.digi-hub.de/viewer/resolver?urn=urn:nbn:de:kobv:11-712066). The library states that the copyright status is unclear or has not been checked.
- **Müllers Großes Deutsches Ortsbuch:** 7th edition, 1938, [DigiBib](https://www.digibib.genealogy.net/viewer/image/130918628D_1938/1/) of CompGen.
- **Official list of municipalities:** Amtliches Gemeindeverzeichnis für das Deutsche Reich, part I, 1939, Elbląg digital library, through the [Internet Archive](https://archive.org/details/dlibra.bibliotekaelblaska.pl.012434-1939.43657794).
- **Places:** [German Wikipedia](https://dumps.wikimedia.org/dewiki/latest/), tables of December 2026, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
- **Ostmark yearbook 1942:** Carl Ueberreuter, Vienna 1941, [findbuch.at](https://www.findbuch.at/ostmark-jahrbuch-1942) of the National Fund of the Republic of Austria for Victims of National Socialism.
- **Directory of Ortsgruppen of the Gau Sudetenland:** [December 1938](https://kramerius.kvkli.cz/view/uuid:0a45614d-93cb-4101-854a-3e3f04a85811) and [May 1939](https://kramerius.kvkli.cz/view/uuid:4f1f129b-072b-4d03-a4e4-27107ed01a73), research library in Liberec (Krajská vědecká knihovna v Liberci).
- **List of all Gaue:** we put it together ourselves, without a single printed source, and tried it on the Gau entries of Kern & Vanberg: it recognises 95% of them.
- **Usual member numbers:** worked out from the cards we have read.
- **Files after 1945:** catalogue entries (CC0) from the [Deutsche Digitale Bibliothek](https://www.deutsche-digitale-bibliothek.de/): state archives of Nordrhein-Westfalen, Baden-Württemberg, Schleswig-Holstein and Berlin, Brandenburgisches Landeshauptarchiv and Bundesarchiv.

The terms of each source apply; please cite the library or archive that holds a book.

## Licence

- **Code:** [MIT](LICENSE).
- **Readings and corrections by contributors:** [CC0](https://creativecommons.org/publicdomain/zero/1.0/).
- **pdf.js** in `website/public/view/pdfjs/`: Apache-2.0, its decoders have their own licences next to them.
- **Not covered by either:** the scans, which come from the National Archives, and the address book texts on the
  branch `address-books`, which were made from the scans of the libraries and archives named there. Its folder `compgen/`
  is CC BY-SA 4.0.
