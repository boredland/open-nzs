/** How names, dates and numbers are brought into a form that can be searched. Without imports: tools/kern_vanberg.mjs uses it as well. */

/** Only a-z is left: "Müller-Weiß" -> "muellerweiss". */
export const plain = (s: string) => s.toLowerCase().replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue").replace(/ß/g, "ss")
	.normalize("NFD").replace(/[^a-z]/g, "");

/** Cologne phonetics: German names that sound alike get the same digits (Meier = Mayer, Schmidt = Schmitt). */
export function sound(name: string): string {
	const s = plain(name);
	let out = "";
	for (let i = 0; i < s.length; i++) {
		const c = s[i], before = s[i - 1] ?? "", after = s[i + 1] ?? "";
		let d: string;
		if ("aeijouy".includes(c)) d = "0";
		else if (c === "h") d = ""; // silent, and does not separate its neighbours
		else if (c === "b") d = "1";
		else if (c === "p") d = after === "h" ? "3" : "1";
		else if (c === "d" || c === "t") d = after && "csz".includes(after) ? "8" : "2";
		else if ("fvw".includes(c)) d = "3";
		else if ("gkq".includes(c)) d = "4";
		else if (c === "c") d = (i === 0 ? /[ahkloqrux]/ : /[ahkoqux]/).test(after) && !(before && "sz".includes(before)) ? "4" : "8";
		else if (c === "x") d = before && "ckq".includes(before) ? "8" : "48";
		else if (c === "l") d = "5";
		else if (c === "m" || c === "n") d = "6";
		else if (c === "r") d = "7";
		else d = "8"; // s, z
		for (const x of d) if (out.at(-1) !== x) out += x;
	}
	return out.slice(0, 1) + out.slice(1).replace(/0/g, "");
}

/** "30.7.84", "7.1884" or "1884" as the start of a year-month-day date. As on the cards, 27 means 1927 and 28 means 1828. */
export function born(raw: string): string | null {
	const n = raw.match(/\d+/g) ?? [];
	if (/^\s*\d{4}-\d{1,2}(-\d{1,2})?\s*$/.test(raw)) n.reverse();
	const year = n.at(-1) ?? "";
	if (!n.length || n.length > 3 || !(year.length === 4 || (year.length === 2 && n.length > 1))) return null;
	const [month, day] = [n.at(-2), n.at(-3)].map((x) => (x === undefined ? undefined : Number(x)));
	if ((month !== undefined && (month < 1 || month > 12)) || (day !== undefined && (day < 1 || day > 31))) return null;
	const full = year.length === 4 ? year : String(Number(year) + (Number(year) <= 45 ? 1900 : 1800));
	return [full, month, day].filter((x) => x !== undefined).map((x) => String(x).padStart(2, "0")).join("-");
}

/** Digits only, without zeros in front. */
export const digits = (s: string) => s.replace(/\D/g, "").replace(/^0+/, "");
