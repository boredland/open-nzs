/** The database of unchecked entries for the viewer's search, from the Kern & Vanberg dataset (CC0, doi:10.7910/DVN/POLB8B).
 *  node tools/kern_vanberg.mjs COLUMNS OUT   COLUMNS holds the folders ok and zk made by rdata_columns.c.
 *  OUT gets 000.sql with the tables and then parts of 200,000 cards. Load them in order: wrangler d1 execute LEADS --remote --file.
 *  A part can be loaded again; what is there already stays as it is. */
import { createReadStream, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createInterface } from "node:readline";
import { born, digits, plain, sound } from "../coordinator/src/names.ts";

const SHOWN = ["nachname", "vorname", "geb_datum", "geb_ort", "beruf_stand", "nsdap_mitgl_nr", "aufn_eingetr", "wohnort", "strasse", "hausnummer", "ortsgr", "gau"]; // as in leads.ts
export const TABLES = `CREATE TABLE IF NOT EXISTS leads (reel TEXT, frame INTEGER, card INTEGER, surname TEXT, first TEXT, born TEXT, number TEXT, place TEXT, data TEXT, PRIMARY KEY (reel, frame, card)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS leads_name ON leads (surname, first, born);
CREATE INDEX IF NOT EXISTS leads_born ON leads (born) WHERE born != '';
CREATE INDEX IF NOT EXISTS leads_number ON leads (number) WHERE number != '';
CREATE TABLE IF NOT EXISTS sounds (sound TEXT, surname TEXT, PRIMARY KEY (sound, surname)) WITHOUT ROWID;
`;
const text = (s) => `'${s.replaceAll("'", "''")}'`;

/** One card as a row, or null if there is no name to find it by. */
export function row(folder, reel, frame, card, values) {
	const v = values.map((x) => (x === "\\N" ? "" : x.replace(/[\0-\x1f]+/g, " ").trim()));
	if (!v[0] && !v[1]) return null;
	return [(folder === "ok" ? "O" : "K") + reel.replace("`", "%60"), Number(frame), card, plain(v[0]), plain(v[1]), born(v[2]) ?? "", digits(v[5]),
		[v[3], v[7], v[10]].map(plain).join(" ").trim(), v.join("\t").trimEnd()];
}
/** Statements of less than 100 kB, D1's limit. */
export function* inserts(table, rows) {
	let list = [], size = 0;
	const made = () => `INSERT OR IGNORE INTO ${table} VALUES\n${list.join(",\n")};\n`;
	for (const r of rows) {
		const s = `(${r.map((x) => (typeof x === "number" ? x : text(x))).join()})`, bytes = Buffer.byteLength(s) + 2;
		if (size + bytes > 90_000) { yield made(); list = []; size = 0; }
		list.push(s); size += bytes;
	}
	if (list.length) yield made();
}

async function main([columns, out]) {
	mkdirSync(out, { recursive: true });
	writeFileSync(`${out}/000.sql`, TABLES);
	const names = new Set();
	let part = 0, total = 0, rows = [];
	const save = (table = "leads") => {
		if (rows.length) writeFileSync(`${out}/${String(++part).padStart(3, "0")}.sql`, [...inserts(table, rows)].join(""));
		rows = [];
	};
	for (const folder of ["ok", "zk"]) {
		const order = readFileSync(`${columns}/${folder}/meta`, "utf8").match(/names:(.*)/)[1].split("|").map((s) => s.trim());
		const column = (name) => {
			if (!order.includes(name)) throw Error(`no column ${name}`);
			const file = `${columns}/${folder}/${String(order.indexOf(name) + 1).padStart(3, "0")}.txt`;
			return createInterface({ input: createReadStream(file, { highWaterMark: 1 << 20 }), crlfDelay: Infinity })[Symbol.asyncIterator]();
		};
		const read = ["file_ID", "page_ID", "no_membership_card", ...SHOWN].map(column);
		let image = "", card = 0;
		for (;;) {
			const next = await Promise.all(read.map((r) => r.next()));
			if (next.some((x) => x.done)) {
				if (!next.every((x) => x.done)) throw Error("columns of different length");
				break;
			}
			const [reel, frame, none, ...values] = next.map((x) => x.value);
			card = image === `${reel}/${frame}` ? card + 1 : 1;
			image = `${reel}/${frame}`;
			const r = none === "1" ? null : row(folder, reel, frame, card, values);
			if (!r) continue;
			if (r[3].length > 2) names.add(r[3]);
			total++;
			if (rows.push(r) === 200_000) save();
		}
		save();
	}
	rows = [...names].map((n) => [sound(n), n]);
	save("sounds");
	console.log(`${total} cards, ${names.size} surnames, ${part + 1} files`);
}
if (import.meta.main) await main(process.argv.slice(2));
