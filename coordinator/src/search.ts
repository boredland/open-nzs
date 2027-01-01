/** Search over the finished cards (D1), for the viewer. The data is the public download, loaded by the judge's machine. */
import { fail } from "./hub";
import { born, digits, plain, sound } from "./names";

export const REEL = /^A3340-MF(KL|OK)-[A-Z]+\d+([A-Z]|%60)?$/;

const TABLE = [
	`CREATE TABLE IF NOT EXISTS cards (reel TEXT, frame INTEGER, card INTEGER, surname TEXT, sound TEXT, first TEXT, born TEXT, number TEXT, old TEXT, place TEXT, data TEXT,
	  PRIMARY KEY (reel, frame, card)) WITHOUT ROWID`,
	"CREATE INDEX IF NOT EXISTS by_surname ON cards (surname)",
	"CREATE INDEX IF NOT EXISTS by_sound ON cards (sound)",
	"CREATE INDEX IF NOT EXISTS by_born ON cards (born)",
	"CREATE INDEX IF NOT EXISTS by_number ON cards (number)",
	"CREATE INDEX IF NOT EXISTS by_old ON cards (old) WHERE old IS NOT NULL",
];

export interface Card {
	frame: number;
	card: number;
	born: string | null; // year-month-day
	fields: Record<string, [value: string | null, status: string]>;
	files?: Akte[]; // files probably about the same person
}
/** A file in the Deutsche Digitale Bibliothek (id, short name of the archive), or another with its signature, the archive's full name and perhaps an address. */
export type Akte = ({ id: string } | { ref: string; url?: string }) & { archive: string; scan: boolean; several?: boolean }; // several: about other people too
const PAGES = /^https:\/\/((www\.)?arcinsys\.[a-z-]+\.de\/arcinsys\/detailAction\?detailid=[a-z]\d+|apertus\.rlp\.de\/index\.php\?PLINK=1&ID=[0-9a-f-]{36})$/;
const short = (x: unknown) => typeof x === "string" && /^[^<>\p{Cc}]{3,120}$/u.test(x);
/** Whether a card's list of files is as it should be. Older judges send none. */
export const isFiles = (f: any) => f === undefined || (Array.isArray(f) && f.length <= 5
	&& f.every((x) => (x?.ref === undefined
		? /^[0-9A-Z]{32}$/.test(x?.id) && ["nrw", "bw", "sh", "bb", "be", "rkk"].includes(x.archive)
		: x.id === undefined && short(x.ref) && short(x.archive) && (x.url === undefined || PAGES.test(x.url))) && typeof x.scan === "boolean"
		&& [undefined, true, false].includes(x.several)));

/** Replace the cards of one stretch of a reel. Rows that did not change are not written again. */
export async function load(db: D1Database, reel: string, from: number, to: number, cards: Card[]): Promise<void> {
	const rows = cards.map((c) => {
		const v = (f: string) => c.fields[f]?.[0] ?? "";
		return [c.frame, c.card, plain(v("nachname")), sound(v("nachname")), plain(v("vorname")), c.born ?? "", digits(v("nsdap_mitgl_nr")), digits(v("nsdap_mitgl_nr_alt")) || null,
			["geb_ort", "wohnort", "ortsgr"].map((f) => plain(v(f))).join(" "), JSON.stringify(c.files?.length ? { ...c.fields, [FILES]: c.files } : c.fields)];
	});
	const json = JSON.stringify(rows);
	const pick = Array.from({ length: 10 }, (_, i) => `value ->> ${i}`).join();
	await db.batch([
		...TABLE.map((t) => db.prepare(t)),
		db.prepare(`DELETE FROM cards WHERE reel = ?1 AND frame BETWEEN ?2 AND ?3
			AND (frame, card) NOT IN (SELECT value ->> 0, value ->> 1 FROM json_each(?4))`).bind(reel, from, to, json),
		db.prepare(`INSERT INTO cards SELECT ?1, ${pick} FROM json_each(?2) WHERE true
			ON CONFLICT DO UPDATE SET surname = excluded.surname, sound = excluded.sound, first = excluded.first, born = excluded.born,
			  number = excluded.number, old = excluded.old, place = excluded.place, data = excluded.data
			WHERE data != excluded.data OR born != excluded.born OR sound != excluded.sound`).bind(reel, json),
	]);
}

const FILES = "+files"; // kept among the fields, whose names never start like this
interface Row {
	reel: string;
	frame: number;
	card: number;
	data: string;
}
async function rows(statement: () => D1PreparedStatement) {
	try {
		return (await statement().all<Row>()).results.map(({ data, ...r }) => {
			const { [FILES]: files = [], ...fields } = JSON.parse(data);
			return { ...r, fields: fields as Card["fields"], files: files as NonNullable<Card["files"]> };
		});
	} catch (e) {
		if (String(e).includes("no such table")) return []; // nothing published yet
		throw e;
	}
}

export const onImage = (db: D1Database, reel: string, frame: number) =>
	rows(() => db.prepare("SELECT reel, frame, card, data FROM cards WHERE reel = ? AND frame = ? ORDER BY card").bind(reel, frame));

export const PAGE = 50;
export async function search(db: D1Database, q: Record<string, string | undefined>) {
	const where: string[] = [], args: (string | number)[] = [];
	const add = (sql: string, ...values: string[]) => { where.push(sql); args.push(...values); };
	const surname = plain(q.surname ?? ""), first = plain(q.first ?? ""), place = plain(q.place ?? ""), number = digits(q.number ?? "");
	const code = surname.length > 2 ? sound(surname) : "";
	const starts = (column: string, s: string) => add(`${column} >= ? AND ${column} < ?`, s, s + "~"); // ~ sorts after letters, digits and "-"
	if (code.length > 1) add("((surname >= ? AND surname < ?) OR sound = ?)", surname, surname + "~", code);
	else if (surname) starts("surname", surname);
	if (first) add("first LIKE ?", `%${first}%`);
	if (q.born?.trim()) starts("born", born(q.born) ?? fail(400, "born"));
	if (number) add("(number = ? OR old = ?)", number, number);
	if (place) add("(' ' || place) LIKE ?", `% ${place}%`);
	if (!where.length) fail(400, "empty");
	const skip = Math.min(10_000, Math.max(0, Math.trunc(Number(q.skip)) || 0));
	const hits = await rows(() => db.prepare(`SELECT reel, frame, card, data FROM cards WHERE ${where.join(" AND ")}
		ORDER BY surname = ? DESC, substr(surname, 1, ?) = ? DESC, surname, first, born, reel, frame, card LIMIT ${PAGE + 1} OFFSET ?`)
		.bind(...args, surname, surname.length, surname, skip));
	return { hits: hits.slice(0, PAGE), more: hits.length > PAGE && skip + PAGE <= 10_000 };
}
