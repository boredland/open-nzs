import { find, parse, wide } from "/books/find.js";

const LIST = "https://raw.githubusercontent.com/boredland/open-nzs/refs/heads/address-books/places.csv";
const params = new URLSearchParams(location.search);
const lang = (params.get("lang") ?? navigator.language).startsWith("de") ? "de" : "en";
const T = {
	en: {
		title: "Address books", lead: "Which old address books cover an address? The editions nearest 1938 come first.", search: "Search the cards", other: "Deutsch",
		label: "Town or address", go: "Find books", loading: "Loading the list …", failed: "The list did not load. Try again later.",
		none: "We have no book for this place. Try the next larger town or the district.", count: (n) => n === 1 ? "1 book" : `${n} books`, near: "Similar places and districts", within: "Books of other places that probably cover it too",
		text: "Text", part: (i) => `Text, part ${i}`, size: (mb) => `${mb} MB`, scan: "Original at the library", misread: "poorly recognised, names are often wrong",
		wide: (n) => `${n} more books cover the whole country or large regions`, hint: "The text was recognised by a machine and has errors: if you don't find a name, that proves nothing. Compare with the original. Please don't use the books while you read cards; a reading should only say what the card says.",
		all: (n, p) => [`${n} books for ${p} places. `, "Whole list (CSV)"],
	},
	de: {
		title: "Adressbücher", lead: "Welche alten Adressbücher passen zu einer Adresse? Die Ausgaben, die am nächsten an 1938 liegen, stehen oben.", search: "Karten durchsuchen", other: "English",
		label: "Ort oder Adresse", go: "Bücher finden", loading: "Die Liste lädt …", failed: "Die Liste ließ sich nicht laden. Versuch es später noch einmal.",
		none: "Für diesen Ort haben wir kein Buch. Versuch es mit der nächstgrößeren Stadt oder dem Kreis.", count: (n) => n === 1 ? "1 Buch" : `${n} Bücher`, near: "Ähnliche Orte und Kreise", within: "Bücher anderer Orte, in denen er wahrscheinlich auch steht",
		text: "Text", part: (i) => `Text, Teil ${i}`, size: (mb) => `${mb} MB`, scan: "Original bei der Bibliothek", misread: "schlecht erkannt, Namen stimmen oft nicht",
		wide: (n) => `${n} weitere Bücher gelten für das ganze Land oder große Gebiete`, hint: "Der Text ist maschinell erkannt und enthält Fehler: Findest du einen Namen nicht, beweist das nichts. Vergleich mit dem Original. Bitte benutz die Bücher nicht, während du Karten liest; eine Lesung soll nur sagen, was auf der Karte steht.",
		all: (n, p) => [`${n} Bücher für ${p} Orte. `, "Ganze Liste (CSV)"],
	},
}[lang];
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };

document.documentElement.lang = lang;
document.title = T.title;
for (const [id, t] of Object.entries({ title: T.title, lead: T.lead, search: T.search, lang: T.other, ql: T.label, go: T.go, hint: T.hint, state: T.loading })) $(id).textContent = t;
$("home").href = lang === "de" ? "/de/" : "/";
$("search").href = `/view/?lang=${lang}`;

const link = (href, textContent) => /^https?:/.test(href) ? el("a", { href, textContent, target: "_blank", rel: "noopener" }) : "";
const size = (n) => T.size(Math.max(0.1, n / 1e6).toLocaleString(lang, { maximumFractionDigits: 1 }));
const books = (rows) => el("ul", {}, ...rows.map((r) => {
	const files = r.text.split(" ");
	return el("li", {}, r.title.split(" | ")[0].replaceAll("/", ", "), el("div", {},
		...files.map((f, i) => link(f, files.length > 1 ? T.part(i + 1) : T.text)), el("span", { className: "dim", textContent: size(r.characters) }),
		link(r.source, T.scan), r.note ? el("span", { className: "open", textContent: T.misread }) : ""));
}));

let rows = [];
function show(query) {
	const other = new URLSearchParams({ lang: lang === "de" ? "en" : "de", ...(query && { q: query }) });
	$("lang").href = `?${other}`;
	$("list").replaceChildren();
	$("state").textContent = "";
	if (!query) return;
	const { same, near, within } = find(rows, query);
	const n = same.length + near.length + within.length;
	$("state").textContent = n ? T.count(n) : T.none;
	if (same.length) $("list").append(books(same));
	if (near.length) $("list").append(...(same.length ? [el("h2", { textContent: T.near })] : []), books(near));
	if (within.length) $("list").append(el("h2", { textContent: T.within }), books(within));
}
$("form").onsubmit = (e) => {
	e.preventDefault();
	const q = $("q").value.trim();
	history.replaceState(null, "", `?${new URLSearchParams({ lang, ...(q && { q }) })}`);
	show(q);
};
$("q").value = params.get("q") ?? "";
try {
	const r = await fetch(LIST);
	if (!r.ok) throw Error(r.status);
	rows = parse(await r.text());
	const places = [...new Set(rows.filter((r) => !wide(r)).map((r) => r.place))];
	$("places").append(...places.map((value) => el("option", { value })));
	const [count, whole] = T.all(rows.length.toLocaleString(lang), places.length.toLocaleString(lang));
	$("all").append(count, link(LIST, whole));
	const large = rows.filter(wide);
	$("wide").querySelector("summary").textContent = T.wide(large.length);
	$("wide").querySelector("div").append(books(large));
	$("wide").hidden = !large.length;
	show($("q").value.trim());
} catch { $("state").textContent = T.failed; }
