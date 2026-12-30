# Checking readings against other evidence

Two readers often disagree: on 24 random images, two different models agreed on every
name, birth date and number for only 6 to 11 of them. Other evidence can settle many of
those cases without paying for more readings.

## Rules

1. Readers never see this evidence. It is applied afterwards, to choose between values
   that somebody actually read on the card.
2. It never changes a value and never counts as a reading. It is stored beside the value.
3. No match is not evidence against a value.

## Sources, in the order worth building

Measured on 2026-12-27 with the 304 test frames (values on which Qwen and Gemma agree)
and 20 hand-checked images. Small samples: treat the numbers as a first impression.

| Check | Helps with | First measurement |
|---|---|---|
| **Order on the film.** Cards are filed by name, so a surname must fit between its neighbours. | surname | Order held for 92 of 95 neighbouring pairs, though these were often hundreds of frames apart. File order is partly phonetic (Paetzold/Petzold). |
| **Member number against admission date.** Numbers were given out in blocks. | leading digits, dates | In the judge, see [below](#member-number-against-admission-date). Does not catch errors in the last digits. |
| **Same person in both card files** (MFKL and MFOK). Two separately written cards. | everything | Not measured. Needs matching reels to be read first. |
| **List of places**, see [below](#list-of-places). | birthplace, residence, Ortsgruppe | In the judge. Picks the right one of two similar readings in about 9 of 10 cases. Not proof: many wrong readings are places too. |
| **Places in Wikipedia**, see [below](#places-in-wikipedia). | birthplace, residence, Ortsgruppe | In the judge, asked last. Decides 21 more fields on the first complete reel, 14 of them birthplaces. |
| **Common Ortsgruppen**, see [below](#common-ortsgruppen). | Ortsgruppe | In the judge. With the list of places it decides 160 instead of 98 disputed ones on the first complete reel. |
| **Printed Ortsgruppen** of Austria and the Sudetenland, see [below](#printed-ortsgruppen). | Ortsgruppe | In the judge. Decides few fields, but finds names that two readers misread alike. |
| **Closed list of Gaue**, see [below](#list-of-gaue). | Gau | In the judge. Decides 206 of 537 disputed Gaue on the first complete reel. |
| **Address books**, see [address-books.md](address-books.md). | surname, first name, street, occupation | GenWiki lists a book from 1925-45 for the town of 80 of 174 cards. Some have searchable text (Linz), others only scans. |

## Order on the film, measured (27 December 2026)

100 random reels, 20 frames each, read by GLM-5.3-Flash and Qwen4 35B. Neighbours were
often over 100 frames apart; once whole reels are read they will be much closer.

**The order:** as in a telephone book, by surname with ä = ae, ö = oe, ü = ue. Names that sound alike are often mixed
(Heyden, Haidn; Lencke among Lemke). The first three letters lay between those of the nearest
agreed neighbours in 95-96% of cases.

**Rule tested:** take the longest run of agreed names that is in order, so that single misread
names drop out. A disputed surname is decided if, by its first three letters, one reading fits
between its neighbours and the other does not, in both plain and phonetic spelling.

| | Result |
|---|---|
| Disputed surnames decided | 298 of 924 (32%) |
| Blind check of 36 of them on the card | 32 exactly right, 4 where neither reading was exact but the closer one was chosen, 0 wrong |
| Frames with all main fields settled | 712 before, 770 after, of 1,991 |

**Also finds errors both models share.** 35 agreed surnames did not fit their place. On the 30 that
could be checked, 28 were misread by both models (König for Hönig, Föckel for Jäckel, Schumann for
Lehmann), one was a struck-out former name, and only one was right (Lencke). Two
different model families agreeing is therefore not proof, least of all for typed capitals.

The first version sorted ä as a; the table was measured with it. The complete reel below showed
that this is wrong.

The assistant (Claude) that wrote the rules also did all the checking in this document.

### One complete reel

Reel A3340-MFOK-G0025 (2,960 frames, 2,155 of them card fronts, 1,431 handwritten), read by the
same two models. 2,142 frames were read by both.

| | Result |
|---|---|
| Surnames both models agree on | 1,960, of which 1,848 are in order |
| Disputed surnames decided by the first three letters | 637 |
| Disputed surnames decided by the whole name | 840 |
| Blind check of 30 decided only by the whole name | 28 right, 0 wrong, 2 could not be judged |

The whole name is only safe with close neighbours, so it is used for finished reels only. There a
name must fit between its third-nearest agreed neighbours on each side, which allows for cards
that are slightly out of place.

### In the judge

- **No card on the image:** two readers who both see no card front settle a frame. All 31 such
  images of the complete reel and 36 of the 209 from the other reels were looked at: backs,
  photos, dividers and cross-reference slips, no card front.
- **Disputed surname:** if only one reading fits its place, the field becomes `supported`, with
  both neighbours stored under `film`. One reading plus an `[unclear]` is not enough.
- **Agreed surname in the wrong place:** it becomes `misplaced` and the frame gets another reader.
  If that reader sees a name that fits, that name is `supported`. After four readings a person decides.
- **Film order against address book:** if they contradict each other, the surname stays disputed.
- **Waiting:** groups are judged once 20 frames of their reel are read, or nothing else in the
  reel is outstanding. The coordinator keeps the settled surnames of each reel for this.

On the 1,991 frames from 100 reels, together with address books: 256 surnames `supported`, 33
`misplaced`, 759 frames finished instead of 712.

### Final check of a finished reel

When nothing in a reel is outstanding except frames waiting for a person, the judge goes through
it once more with the whole-name rule:

- Waiting frames are settled if the order now decides their surname.
- Finished frames whose agreed surname is in the wrong place get another reader.

The complete reel, run through a local coordinator and judge:

| | Result |
|---|---|
| Frames finished before the final check | 608 |
| Waiting frames settled by it | 83 |
| Finished frames sent to another reader | 34; on 33 both models had misread a surname, one was a cross-reference slip |
| Frames finished afterwards | 657 of 2,155, of which 31 show no card front |

This is a lower limit: the third and fourth reader were stand-ins that read nothing, and
no hidden test cards were used. (An earlier version of this table said 705: there the stand-ins
could also come first, and two of them "agreed" that a card was not there.) In most open frames the first name or birth date is
still disputed, which film order cannot settle; in 763 of 1470 the surname is not.

### With a third reader

The frames that stayed open were read by Kimi K3.1 Pro (24-hour batch, reasoning off): 1,555
frames, 40 without a usable answer, about $7. The fourth reader was still an empty stand-in.

| | Two readers | With Kimi |
|---|---|---|
| Frames finished, of 2,155 | 657 | 1,224 |
| Finished frames sent back by the final check | 34 | 74 |

About 595 of 724 typed frames were finished, but fewer than half of the 1,431 handwritten ones.
More than half of the open frames lack only one field on one card.

Blind check of 24 newly finished frames (43 cards, 172 main fields): 169 right, one member number
wrong (649588, the illegible third digit was dropped by two models), two birth years probably
wrong (14 for 99, 07 for 01). A six-digit number with an admission date in 1938 is impossible, so
checking numbers against admission dates would have caught the first.

## Member number against admission date

`numbers.json` holds the usual range of member numbers for 58 admission months, built from
agreed readings with `tools/number_blocks.py`. The judge compares a number with it when at
least two readers give the same admission date:

- An agreed number outside the range becomes `doubtful`, and another reader is asked. If three
  readers agree on it, it stays: some people rejoined and kept an old number.
- For readings that differ, the only number inside the range wins (`supported`), if another
  reading differs from it in one leading digit or only lacks the first one.

If a number was struck out and replaced, the new one counts (`nsdap_mitgl_nr`) and the old one
goes into `nsdap_mitgl_nr_alt` (prompt `read-2`). A reader who gave the old number has no say
about the new one, so the new number still needs two readers. The date is not used on such cards,
because it may belong to either number. In a trial Sonnet separated the two on all five cards tried.
If every reader misses the replacement, nothing notices it.

The last condition came from looking at cards. Without it, 10 of 30 chosen numbers were
wrong: the date preferred a struck-out old number (3 cards), or a digit in the middle had been
read by one model only. With it, 28 of 30 were right. One of the two errors was a last digit that two
models had misread, the other a near tie, which now stays open (at least 100,000 apart).

Effect on stored readings: of about 5,250 agreed numbers 80 became doubtful, and on a sheet of 30
about half were real misreadings, mostly a pale digit that was dropped. 41 numbers were settled
by the date. The number of finished frames hardly changes (1,795 before, 1,773 after): the
check finds errors, it does not save readings.

## List of places

`kartei places` takes about 149,000 spellings of place names from the recognised text of two books:

- *Müllers Großes Deutsches Ortsbuch*, 7th edition, 1938: about 140,000 places, hamlets included.
- *Amtliches Gemeindeverzeichnis für das Deutsche Reich*, 4th edition, 1939, part I: municipalities of
  Germany and Austria.

The Sudetenland is mostly missing. The books and the list stay on the project's computer.

A disputed birthplace, residence or Ortsgruppe becomes `supported` if exactly one of the different
readings is in the list and all others look like it (at least 65 of 100, equally many words, same
numbers). So "Neustadt" does not win over "Wr. Neustadt", which says more. Readings that differ more are usually another entry on the card, not a misread letter.

Measured on 28 December 2026 with the published cards. The truth is the value that two readers or a person
settled, the rival is what another reader saw:

| | Picked right | Wrong | Disputed fields decided |
|---|---|---|---|
| Birthplace | 158 (90%) | 18 | 97 of 986 |
| Residence | 28 (88%) | 4 | 35 of 1,750 |
| Ortsgruppe | 126 (92%) | 11 | 98 of 1,136 |

The rules were adjusted on the same cards, so expect slightly less elsewhere. Some of the "wrong" ones look like
errors both readers shared (Chemitz for Chemnitz). Typical real ones are places outside the list
(Saaz, Zwittau). These fields are therefore less sure than `agreed` ones.

## Places in Wikipedia

`kartei wiki-places` takes 231,000 names out of three tables of German Wikipedia ([dumps](https://dumps.wikimedia.org/dewiki/latest/), CC BY-SA 4.0): towns,
municipalities and their parts in Europe, and the redirects to them, which hold many former German names (Podersam,
Altrohlau). About 182,000 of them are not in the list of places. No names from cards are sent to Wikipedia.

So many names are a risk: of the misread birthplaces, 29% are a place somewhere. A first version, with the same rule as the
list of places, chose "Riedersheim" for Riebersheim and "Schneckenstein" for Schreckenstein. So Wikipedia is asked last, and
a reading only wins if

- it is the only one of the different readings that is a place in Wikipedia,
- no other reading is in any of our lists, not even as a common misreading,
- the others are very much like it (80 of 100), and it has at least five letters.

Measured on 30 December 2026 on reel A3340-MFOK-G0025:

| | Disputed fields decided before | After |
|---|---|---|
| Birthplace | 97 of 986 | 111 |
| Residence | 35 of 1,750 | 41 |
| Ortsgruppe | 166 of 1,136 | 167 |

The images of all 21 new ones: 17 are exactly right. In 3 the place is right, but the card spells it a little differently
("Marksteft" for Marktsteft). One is wrong (Berlin-Schönhausen, which no reader saw). Against settled values the rule picks
the same one in 23 more cases and another one in 7; in 4 of these 7 the settled value was misread, 1 choice was wrong,
2 are unclear. The rule was adjusted on the same cards, so expect slightly less elsewhere.

## Common Ortsgruppen

There is no complete list of Ortsgruppen for the whole Reich we could use yet. `kartei groups` counts instead how often each name stands
on the cards of a Gau, in the Kern & Vanberg dataset (CC0): 131,000 names seen at least twice. A model read these
cards once, so the list contains misread names too. Being in it proves nothing; only the counts are compared.

A disputed Ortsgruppe becomes `supported` if one reading was seen at least 10 times in the card's Gau and at least
10 times as often as every other reading, and the others look like it (as in the list of places). Without a known
Gau, all Gaue count together. If this and the list of places pick different readings, the field stays open.

Measured on 29 December 2026 on reel A3340-MFOK-G0025, with a list made without that reel:

| | Same as settled | Another | Disputed fields decided |
|---|---|---|---|
| List of places alone | 126 (92%) | 11 | 98 of 1,136 |
| Both lists | 205 (93%) | 16 | 160 of 1,136 |

The images of the 16: in 11 the list was right and the settled value misread ("Kleptzig" for Klepzig, "Feisbach" for
Teisbach), in 3 the settled value stands, 2 are not legible. For 416 of the 1,136 there is only one reading, so
nothing to choose from. The rule was chosen on the same reel, so expect slightly less elsewhere.

## Printed Ortsgruppen

The *Ostmark-Jahrbuch* 1942 prints the Ortsgruppen of the seven Austrian Gaue. Its recognised text gave 2,634 names with
Kreis and Gau. In 87 of 93 Kreise their number is exactly the printed one. 49 misread names were corrected, mostly by
comparing them with the other lists; a few errors may remain.

The Gau Sudetenland printed its own directory. The [typewritten edition of May 1939](https://kramerius.kvkli.cz/view/uuid:4f1f129b-072b-4d03-a4e4-27107ed01a73) gave 1,666 names, as many as it
says it has; 37 of 39 Kreise match its number exactly, two are off by one. The [edition of December 1938](https://kramerius.kvkli.cz/view/uuid:0a45614d-93cb-4101-854a-3e3f04a85811) helped to
find misread names. About 100 were corrected, and six other spellings were added.

Both lists stay on the project's computer (`--listed`). The town of a Kreis counts as well, and "Niemes I" also stands
for "Niemes".

- **Disputed:** if exactly one reading is in the list for the card's Gau and the others look like it, it becomes
  `supported`. This outweighs the list of places, which only says that a place of that name exists somewhere. If the
  common Ortsgruppen pick another reading, the field stays open.
- **Agreed:** if the agreed name is not in the list, but another reader saw a similar one that is, the field becomes
  `doubtful`, unless three readers agree. It is then published empty, with all readings. Nobody is asked to read the card again, because
  the Ortsgruppe is not a main field.
- **Not in the list** alone means nothing. Many cards name only the town ("Wien", "Graz"), the list its districts.

Measured on 29 December 2026 on the 212 cards from Austria on reel A3340-MFOK-G0025: two disputed fields decided, one
agreed value made doubtful, nothing else changed. The images of all three show "Saitz", as the list says; two readers had
agreed on "Salitz". Three cards are too few for an error rate.

Measured on 30 December 2026 on the 552 cards from the Sudetenland on the same reel, looking at the images of all changed cards:

- Four disputed fields decided, all right ("Görkau", not "Gürkau").
- Six agreed values made doubtful. In five both readers were wrong ("Bürn" for Bärn, "Rodenstadt" for Bodenstadt),
  the sixth ("Stemberg" for Sternberg) probably is as well.
- A seventh was a false alarm: the card does say "Aussig-Kleischel", the list "Kleische". That spelling was then added,
  so the same rule will be wrong now and then on other cards.

## List of Gaue

Cards shorten the Gau freely, so readers often disagree only about the spelling: "Sud. Land" and "Süd.Land",
"Württembg.-Hohz." and "Württemberg-Hohenzollern". `gaue.py` holds the names the Gaue had between 1925 and
1945 and finds the one an entry means. Each word of a name may be shortened, but it keeps its first letter and
the order of the others. An entry that fits two names equally well means none, and neither does a struck-out one.
Of the 10.8 million Gau entries in Kern & Vanberg's dataset, 95% get a name.

A disputed Gau becomes `supported` if all readings mean the same Gau, or at least one does and the others look
like it (75 of 100: "Steiermart", "Steiermark"). Empty and unreadable readings do not count. The value is a
reading as it stands on the card, not the full name.

Measured on 29 December 2026 on reel A3340-MFOK-G0025:

- 206 of 537 disputed Gaue are decided. In most of the others only one reader saw a Gau at all.
- Settled value against what another reader saw: the rule picks the same Gau 361 times and another one 6 times.
  In 5 of these 6 the settled value was the misread one ("Seiermark", "Westf. Sb."). 273 pairs stay open.
- Kern & Vanberg's reading, for the 94 decided cards that could be matched: the same Gau on 88. The other 6 have
  an entirely different Gau there.

The rules were adjusted on the same entries, so expect slightly less elsewhere.

## A fourth reader for what stays open

With the number check, the replay of the complete reel ends at 1,199 of 2,155 finished frames
(1,224 without it). 100 random frames that three models had left open were read by Claude
Sonnet 5.6 through a subscription (`--backend claude`): no failures, 255 seconds, about 3,800
tokens in and 500 out per frame. Judged with the film order of the finished reel:

| | Three readers | With Sonnet |
|---|---|---|
| Finished, of 100 open frames | 1 | 48 |

At that rate the reel would reach about three quarters. Of the 52 still open, 36 lack one field,
most often the first name.

Blind check of 16 newly finished frames (26 cards, 103 main fields): two wrong. A handwritten
number 9100408 was read as 3100408 by two models, and three models read Paul as Emil (Sonnet did not). One more
card shows a struck-out number and a new one, and the struck-out one was taken. The
prompt `read-1` did not say which of the two counts. One further number was too worn to judge.

### The rest of the reel

Sonnet then read the other 860 open frames with prompt `read-2`: no failures, 19 minutes with
four at a time, 3.3 million tokens in and 0.45 million out. Replayed through the coordinator:

| | Two readers | With Kimi | With Sonnet |
|---|---|---|---|
| Frames finished, of 2,155 | 657 | 1,199 | 1,620 (75%) |

The last two columns include the number check. The remaining 535 frames wait for a person.
Of those, 72 were sent back by the final check after they had been finished.

Blind check of 33 cards from newly finished frames (131 main fields): three wrong, all read
correctly by Sonnet but outvoted (Carl as Karl, Alban as Albin, a corrected birth date), and three
more too unclear to judge.

### Replaced numbers on finished frames

Frames finished with `read-1` were checked for struck-out numbers: 2,080 card tops, twelve to
a sheet, 174 sheets, 0.72 million tokens, three minutes. All 14 known cases hidden among them
were found. 14 more were reported, and all are real. In ten the new number had
been settled already, two frames were still open, and two had been finished with the old number
(242 and 1775). Those two are still among the 1,620 until a person's answer corrects them,
which was tried on a copy of the reel. Readers with
`read-2` report both numbers, so new reels need no such check.

### A stronger model as arbiter

On the 441 frames still open, all four readers count the same, but they are not equally good. Where a
person settled a field, Sonnet had been right in 48 of 70, and Kimi, Qwen and GLM in about 15%.

Claude Fable read 88 frames blind that a person had already answered (0.37 million tokens, 97
seconds). Alone it matched the person in 61 of 88 fields, no better than Sonnet. As an arbiter:

| Rule | Settled | Same as the person |
|---|---|---|
| Fable reads what another reader read | 65 | 52 |
| and a surname fits its place on film | 58 | 50 |
| and no member numbers | 48 | 43 |

The last rule is used. In the five cases that differ, the card clearly supports Fable once and
probably three more times; one date is hidden by a stamp. This second look was not blind.

Fable then read the 338 open frames that no person had answered (1.42 million tokens, six minutes).
The rule settled 286 fields and finished 177 frames. Of 36 of these fields, read before looking at
Fable's value, 33 were right and three could not be decided from the image.

- Such a field gets the status `arbitrated` and the name of the model. It is less sure than
  `agreed`, and is not used as training data or as a neighbour on film.
- Implausible birth dates still go to a person.
- Fable and Sonnet are from the same family and may share mistakes, so an arbiter never counts
  as an independent reading.

## Web search

- **Not for people.** A search can find the Kern & Vanberg transcription of the same card,
  which would then seem to confirm itself. It is also slow and dear for millions of cards,
  and sends names to a search company.
- **For places, occupations and abbreviations** it is fine, once per distinct value, to
  extend the offline lists. A person checks what is added.
