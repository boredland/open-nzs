// Which address books may hold an address? Kept apart from the page, so that it can be tested.

/** Rows of a CSV file as objects; quoted fields may hold commas, quotes and line breaks. */
export function parse(text) {
	const rows = [[]];
	for (const [, quoted, bare, end] of text.matchAll(/(?:"((?:[^"]|"")*)"|([^",\n]*))(,|\r?\n|$)/g)) {
		rows.at(-1).push(quoted?.replaceAll('""', '"') ?? bare);
		if (end === "") break;
		if (end !== ",") rows.push([]);
	}
	const [head, ...rest] = rows.filter((r) => r.length > 1);
	return rest.map((r) => Object.fromEntries(head.map((h, i) => [h, r[i] ?? ""])));
}

const words = (s) => s.toLowerCase().replaceAll("ß", "ss").replace(/ae|oe|ue/g, (x) => x[0]).normalize("NFD").replace(/\p{M}/gu, "")
	.split(/[^\p{L}\d]+/u).filter((w) => w && !/^(land|stadt|kreise?|landkreise?|stadtkreis|am|an|der|dem|die|bei|im|in|ob|und|umgebung|a|d|i|b)$/.test(w));

export const wide = (row) => /^(Deutsches Reich|Provinz|(Ober|Reichs)?post|Postdirektion)/i.test(row.place);

/** Books of the place in an address: of the same name, of similar names, and of other places that cover the village. */
export function find(rows, query) {
	const local = rows.filter((r) => !wide(r)).map((r) => [r, words(r.place), (r.villages ?? "").split("; ").map((v) => words(v).join(" "))]);
	const parts = query.split(/[,;\n]/).map(words).filter((p) => p.length);
	for (let cut = 0; cut < Math.max(0, ...parts.map((p) => p.length)); cut++)
		for (const part of parts) {
			const some = part.slice(0, part.length - cut);
			if (!some.length || some.join("").length < 3) continue;
			const same = local.filter(([, p]) => p.join(" ") === some.join(" "));
			const near = local.filter(([, p]) => p.join(" ") !== some.join(" ") && some.every((w) => p.some((x) => x === w || w.length > 3 && x.startsWith(w))));
			const known = new Set([...same, ...near]);
			const within = local.filter((x) => !known.has(x) && x[2].includes(some.join(" ")))
				.sort(([a], [b]) => Math.abs(a.year - 1938) - Math.abs(b.year - 1938));
			if (known.size || within.length) return { same: same.map(([r]) => r), near: near.map(([r]) => r), within: within.map(([r]) => r) };
		}
	return { same: [], near: [], within: [] };
}
