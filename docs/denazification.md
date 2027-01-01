# Links to denazification files

After 1945, tribunals and committees examined millions of Germans. State archives keep the files, and some
list them online by name. Where an entry fits a card, the viewer and the public data link to it.

**A link means "probably the same person".** It changes nothing on the card and counts as evidence for nothing.
A missing link says nothing either: most files are not listed online. Read the file before you draw
conclusions about anyone.

## Sources

Entries of six collections come from the [Deutsche Digitale Bibliothek](https://www.deutsche-digitale-bibliothek.de/)
(API version 2, metadata CC0):

| Archive | Entries (December 2026) | What they give |
|---|---|---|
| Landesarchiv Nordrhein-Westfalen | about 1.1 million, many with scans | name, birth date, occupation |
| Landesarchiv Baden-Württemberg | about 0.9 million, some with scans | name, birth date, often home, birthplace, occupation |
| Landesarchiv Schleswig-Holstein | about 20,000, naming about 100,000 people | name, birth date |
| Brandenburgisches Landeshauptarchiv | about 22,000, naming about 35,000 people | name, birth date |
| Landesarchiv Berlin | about 3,000, naming about 3,000 people | name, birth date |
| Bundesarchiv, R 9361-V | about 155,000, naming about 127,000 people | files of the Reichskulturkammer |

Many files of Schleswig-Holstein and Brandenburg, and some of Berlin, are about several people. The link then says so.

**The Reichskulturkammer files are not denazification files.** Artists, writers, musicians and journalists had to
be members of this chamber to work. Such a link is shown separately and has its own column in the public data.

More lists come straight from the archives' own catalogues, all started in January 2027:

| Archive | Entries | Link |
|---|---|---|
| Hessisches Landesarchiv, fonds 520 (29 tribunals) | being counted | entry in Arcinsys |
| Niedersächsisches Landesarchiv (Aurich, Hildesheim, Oldenburg, Osnabrück, Stade, Wolfenbüttel) | up to about 440,000 | entry in Arcinsys |
| Staatsarchiv Bremen, 4.66 - I. | about 12,000 | entry in Arcinsys |
| Landeshauptarchiv Koblenz, 856 | about 83,000 | entry in APERTUS |
| Landesarchiv Speyer, R 18 | about 44,000 | entry in APERTUS |
| Landesarchiv des Saarlandes, StKpolS | 5,803, naming about 6,000 people | none, only the signature to ask for |

Hannover and Lüneburg are not online (June 2026). A list counts only once it is fetched completely.

The archives leave out people born too recently. We fetch the whole lists, one page a second, and compare them here,
so no names from the cards are sent anywhere.

### Adding a list

`kartei files` takes every folder in `lists/` with a `source.json`, so another list from one of these systems needs no new code:

```
python tools/fetch_arcinsys.py arcinsys.hessen.de data/denazification/lists/hessen b5489 b5490   # holdings or nodes of the tree
python tools/fetch_apertus.py "R 18" "" data/denazification/lists/speyer                         # holding, first classes
```

Both can be stopped and go on with the same command, and end when the server refuses. Never run `fetch_apertus.py` twice at a
time: its server mixes up answers to simultaneous requests. The list of the Saarland is an XML file from the archive's website,
beside `{"system": "saarland", "archive": "Landesarchiv des Saarlandes"}`. Another kind of catalogue needs a reader in
`client/src/kartei/lists.py`.

## When an entry fits

Surname, first name and full birth date must be settled on the card. Then:

- the birth date is exactly the same,
- the surname is the same or nearly so (85 of 100), and
- one first name is the same or nearly so (75 of 100).

Measured on 28 December 2026 with the 3,336 published cards of reel A3340-MFOK-G0025: 207 (6.2%) had at least one
entry, 199 of them a denazification file, 51 with a scan. With birth years shifted on purpose it was 2 on average,
so about one link in 100 is a coincidence. Two people with the same name and birthday remain possible.
