import type { Item, Kind } from "./hub";
import { fail } from "./hub";

export const FIELDS = new Set(["nachname", "vorname", "geb_datum", "geb_ort", "beruf_stand", "nsdap_mitgl_nr",
	"nsdap_mitgl_nr_alt", "aufn_beantragt", "aufn_eingetr", "wohnort", "strasse", "hausnummer", "ortsgr", "gau", "austritt", "wiedereintritt", "wehrmacht", "gestorben"]);
/** The fields that must agree before a card is finished. */
export const CORE = new Set(["nachname", "vorname", "geb_datum", "nsdap_mitgl_nr"]);
const KINDS = new Set(["front", "back", "photo", "agency", "blank"]);

type Obj = Record<string, unknown>;
const obj = (x: unknown): Obj =>
	typeof x === "object" && x !== null && !Array.isArray(x) ? (x as Obj) : fail(400, "expected an object");
const short = (x: unknown) => (typeof x === "string" ? x.slice(0, 100) : "");

export function isCrop(c: unknown): c is number[] {
	return Array.isArray(c) && c.length === 4 && c.every((v) => typeof v === "number" && v >= 0 && v <= 1)
		&& c[0] < c[2] && c[1] < c[3];
}

/** Check an upload against its lease and keep only known fields. */
export function clean(kind: Kind, items: Item[], raw: unknown): Obj {
	const body = obj(raw);
	const meta = { client: short(body.client), prompt: short(body.prompt) };
	if (kind === "prep") {
		const { pages, bytes, sha256 } = body;
		const frames = Array.isArray(body.frames) ? body.frames : fail(400, "frames missing");
		if (!Number.isInteger(pages) || frames.length !== pages || frames.length > 20_000) fail(400, "one entry per page expected");
		if (typeof sha256 !== "string" || !/^[0-9a-f]{64}$/.test(sha256)) fail(400, "bad sha256");
		return {
			...meta, reel: items[0].reel, pages, bytes: Number(bytes) || 0, sha256,
			frames: frames.map((f: unknown) => {
				const [kind, crop, hand] = Array.isArray(f) ? f : [];
				if (!KINDS.has(kind) || !isCrop(crop)) fail(400, "bad frame entry");
				if (kind !== "front") return [kind, crop];
				if (typeof hand !== "number" || !(hand >= 0 && hand <= 1)) fail(400, "front frames need a handwriting value; please update the client");
				return [kind, crop, hand];
			}),
		};
	}
	const results = obj(body.results);
	const out: Obj = {};
	for (const item of items) {
		const group = obj(results[item.id] ?? fail(400, `group ${item.id} is missing`));
		out[item.id] = Object.fromEntries(item.frames!.map(({ frame }) => {
			const r = obj(group[frame] ?? fail(400, `frame ${frame} of group ${item.id} is missing`));
			if (typeof r.error === "string") return [frame, { error: r.error.slice(0, 200) }];
			if (!Array.isArray(r.cards) || r.cards.length > 4) fail(400, `bad cards for frame ${frame}`);
			return [frame, {
				cards: (r.cards as unknown[]).map((c) => Object.fromEntries(
					Object.entries(obj(c))
						.filter(([k, v]) => FIELDS.has(k) && typeof v === "string" && v.trim())
						.map(([k, v]) => [k, (v as string).trim().slice(0, 200)]))),
				...(r.notes === true && { notes: true }), // this reader was asked for the last four fields
			}];
		}));
	}
	return { ...meta, results: out };
}
