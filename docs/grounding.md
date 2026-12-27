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
| **Member number against admission date.** Numbers were given out in blocks. | leading digits, dates | May 1937: 40 cards, most between 4.1 and 5.9 million. Does not catch errors in the last digits. |
| **Same person in both card files** (MFKL and MFOK). Two separately written cards. | everything | Not measured. Needs matching reels to be read first. |
| **Place list** (GeoNames, later GOV and Meyers). | birthplace, residence, Ortsgruppe | Contained 34 of 41 correct places, but also 29 of 87 wrong readings. Good for choosing between two values, not as proof. |
| **Closed list of Gaue**, with places per Gau. | Gau, Ortsgruppe | Not measured. |
| **Address books**, see [address-books.md](address-books.md). | surname, first name, street, occupation | GenWiki lists a book from 1925-45 for the town of 80 of 174 cards. Some have searchable text (Linz), others only scans. |

## Order on the film, measured (27 December 2026)

100 random reels, 20 frames each, read by GLM-5.3-Flash and Qwen4 35B. Neighbours were
often over 100 frames apart; once whole reels are read they will be much closer.

**The order:** alphabetical by surname, with ä = ae = a. Names that sound alike are often mixed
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

The assistant (Claude) that wrote the rule also did the checking.

### In the judge

- **Disputed surname:** if only one reading fits its place, the field becomes `supported`, with
  both neighbours stored under `film`. One reading plus an `[unclear]` is not enough.
- **Agreed surname in the wrong place:** it becomes `misplaced` and the frame gets another reader.
  If that reader sees a name that fits, that name is `supported`. After four readings a person decides.
- **Film order against address book:** if they contradict each other, the surname stays disputed.
- **Waiting:** groups are judged once 20 frames of their reel are read, or nothing else in the
  reel is outstanding. The coordinator keeps the settled surnames of each reel for this.

On the same 1,991 frames, together with address books: 277 surnames `supported`, 35 `misplaced`,
759 frames finished instead of 712. A frame closed early is not checked again when closer
neighbours arrive later; a final pass over finished reels would find more shared errors.


## Web search

- **Not for people.** A search can find the Kern & Vanberg transcription of the same card,
  which would then seem to confirm itself. It is also slow and dear for millions of cards,
  and sends names to a search company.
- **For places, occupations and abbreviations** it is fine, once per distinct value, to
  extend the offline lists. A person checks what is added.
