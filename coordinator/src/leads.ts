/** Unchecked entries of the Kern & Vanberg dataset (CC0), to find people on reels we have not finished. They are leads, never results:
 *  they do not enter the readings, the download or the check. tools/kern_vanberg.mjs makes the database. */
import { type Env, fail } from "./hub";
import { born, digits, plain, sound } from "./names";

const FIELDS = ["nachname", "vorname", "geb_datum", "geb_ort", "beruf_stand", "nsdap_mitgl_nr", "aufn_eingetr", "wohnort", "strasse", "hausnummer", "ortsgr", "gau"];
interface Row {
	reel: string;
	frame: number;
	card: number;
	data: string;
}
/** "OG0025" is A3340-MFOK-G0025, "KA0001" is A3340-MFKL-A0001. */
const long = (r: string) => `A3340-MF${r[0] === "O" ? "OK" : "KL"}-${r.slice(1)}`;
const short = (r: string) => (r.startsWith("A3340-MFOK-") ? "O" : "K") + r.slice(11);

async function rows(statement: () => D1PreparedStatement) {
	try {
		return (await statement().all<Row>()).results.map(({ reel, data, ...r }) => {
			const values = data.split("\t");
			return { reel: long(reel), ...r, fields: Object.fromEntries(FIELDS.flatMap((f, i) => (values[i] ? [[f, values[i]]] : []))) as Record<string, string> };
		});
	} catch (e) {
		if (String(e).includes("no such table")) return []; // not loaded
		throw e;
	}
}

export const leadsOn = (env: Env, reel: string, frame: number) =>
	rows(() => env.LEADS.prepare("SELECT reel, frame, card, data FROM leads WHERE reel = ? AND frame = ? ORDER BY card").bind(short(reel), frame));

const PAGE = 50, LAST = 10_000;
export async function searchLeads(env: Env, q: Record<string, string | undefined>) {
	const args: (string | number)[] = [], use = (v: string | number) => `?${args.push(v)}`; // numbered, because the parts of a union share them
	const surname = plain(q.surname ?? ""), first = plain(q.first ?? ""), number = digits(q.number ?? ""), place = plain(q.place ?? "");
	const day = q.born?.trim() ? born(q.born) ?? fail(400, "born") : "";
	// Anything less would go through a large part of 12 million rows: a first name, a place or a birth year alone
	if (!surname && !number && day.length < 7) return { hits: [], seen: 0, more: false };
	const more: string[] = [];
	// With a surname, a year alone must not lead the search: the plus keeps SQLite from going through everybody born that year
	const by = surname && day.length < 10 ? "+born" : "born";
	if (day) more.push(`born != '' AND ${by} >= ${use(day)} AND ${by} < ${use(day + "~")}`);
	if (number) more.push(`number != '' AND number = ${use(number)}`);
	if (first) more.push(`first LIKE ${use(`%${first}%`)}`);
	if (place) more.push(`(' ' || place) LIKE ${use(`% ${place}%`)}`);
	const name = use(surname), from = (where: string) => `SELECT reel, frame, card, surname, first, born FROM leads WHERE ${[where, ...more].filter(Boolean).join(" AND ")}`;
	let found = from("");
	if (surname.length > 2) {
		const starts = `surname >= ${name} AND surname < ${use(surname + "~")}`;
		// Two parts, each of which an index answers without touching the cards: about seven times faster than one with OR
		found = `${from(starts)} UNION ALL ${from(`surname IN (SELECT surname FROM sounds WHERE sound = ${use(sound(surname))}) AND NOT (${starts})`)}`;
	} else if (surname) found = from(`surname = ${name}`);
	const order = (t: string) => `${t}surname = ${name} DESC, substr(${t}surname, 1, ${surname.length}) = ${name} DESC, ${t}surname, ${t}first, ${t}born, reel, frame, card`;
	const skip = Math.min(LAST, Math.max(0, Math.trunc(Number(q.skip)) || 0));
	const list = await rows(() => env.LEADS.prepare(`SELECT reel, frame, card, data FROM (SELECT * FROM (${found}) ORDER BY ${order("")} LIMIT ${PAGE + 1} OFFSET ${use(skip)}) h
		JOIN leads USING (reel, frame, card) ORDER BY ${order("h.")}`).bind(...args));
	const hits = list.slice(0, PAGE);
	return { hits: await unfinished(env, hits), seen: hits.length, more: list.length > PAGE && skip + PAGE <= LAST };
}

/** Without the images whose cards we have published ourselves. */
async function unfinished<T extends { reel: string; frame: number }>(env: Env, hits: T[]): Promise<T[]> {
	if (!hits.length) return hits;
	try {
		const { results } = await env.SEARCH.prepare("SELECT DISTINCT reel, frame FROM cards WHERE (reel, frame) IN (SELECT value ->> 0, value ->> 1 FROM json_each(?))")
			.bind(JSON.stringify(hits.map((h) => [h.reel, h.frame]))).all<{ reel: string; frame: number }>();
		const done = new Set(results.map((r) => `${r.reel}/${r.frame}`));
		return hits.filter((h) => !done.has(`${h.reel}/${h.frame}`));
	} catch (e) {
		if (String(e).includes("no such table")) return hits;
		throw e;
	}
}
