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

const PAGE = 50;
export async function searchLeads(env: Env, q: Record<string, string | undefined>) {
	const where: string[] = [], args: (string | number)[] = [];
	const add = (sql: string, ...values: string[]) => { where.push(sql); args.push(...values); };
	const surname = plain(q.surname ?? ""), first = plain(q.first ?? ""), number = digits(q.number ?? ""), place = (q.place ?? "").trim().replace(/[%_\t]/g, " ");
	if (surname) add("(surname >= ? AND surname < ? OR surname IN (SELECT surname FROM sounds WHERE sound = ?))", surname, surname + "~", surname.length > 2 ? sound(surname) : "");
	if (q.born?.trim()) { const b = born(q.born) ?? fail(400, "born"); add("born != '' AND born >= ? AND born < ?", b, b + "~"); }
	if (number) add("number != '' AND number = ?", number);
	// A first name or a place alone would have to go through millions of rows
	if (!where.length) return { hits: [], seen: 0, more: false };
	if (first) add("first LIKE ?", `%${first}%`);
	if (place) add("data LIKE ?", `%${place}%`);
	const skip = Math.min(10_000, Math.max(0, Math.trunc(Number(q.skip)) || 0));
	const found = await rows(() => env.LEADS.prepare(`SELECT reel, frame, card, data FROM leads WHERE ${where.join(" AND ")}
		ORDER BY surname = ? DESC, substr(surname, 1, ?) = ? DESC, surname, first, born, reel, frame, card LIMIT ${PAGE + 1} OFFSET ?`)
		.bind(...args, surname, surname.length, surname, skip));
	const hits = found.slice(0, PAGE);
	return { hits: await unfinished(env, hits), seen: hits.length, more: found.length > PAGE };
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
