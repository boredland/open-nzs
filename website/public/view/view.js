import { api, signIn } from "/signin.js";
import { PDFDataRangeTransport, GlobalWorkerOptions, getDocument } from "/view/pdfjs/pdf.min.mjs";
GlobalWorkerOptions.workerSrc = "/view/pdfjs/pdf.worker.min.mjs";

const params = new URLSearchParams(location.search);
const lang = (params.get("lang") ?? navigator.language).startsWith("de") ? "de" : "en";
const T = {
	en: {
		title: "Search the cards", read: "Read cards", other: "Deutsch", find: "Search", marks: "Bookmarks",
		names: { nachname: "Surname", vorname: "First name", geb_datum: "Birth date", geb_ort: "Birthplace", beruf_stand: "Occupation", nsdap_mitgl_nr: "Member number", nsdap_mitgl_nr_alt: "Older number", aufn_beantragt: "Admission applied for", aufn_eingetr: "Joined", wohnort: "Town", strasse: "Street", hausnummer: "House number", ortsgr: "Local group", gau: "Gau (region)", austritt: "Left, expelled or struck off", wiedereintritt: "Rejoined", wehrmacht: "Military service", gestorben: "Died" },
		form: { surname: "Surname", first: "First name", born: "Born", number: "Member number", place: "Place (birthplace, home or local group)" },
		go: "Search", more: "Show more", searching: "Searching …", none: "No checked card found.", count: (n, more) => more ? `The first ${n} hits` : n === 1 ? "1 hit" : `${n} hits`,
		bad: { empty: "Fill in at least one field.", born: "Write the birth date like 1884, 7.1884 or 30.7.1884." },
		scope: (n, reels) => `The search covers ${n} cards from ${reels} of 5,443 reels. If someone is missing here, that means nothing yet. You can leaf through every reel.`,
		leads: "Unchecked entries", leadsnote: "From the Kern & Vanberg dataset (CC0): a model read each card once and nobody checked it. Always look at the scan.", unchecked: "Not checked. A model read this card once, for the Kern & Vanberg dataset.",
		reel: "Reel", image: "Image", of: (n) => `of ${n}`, central: "central file", local: "local group file",
		mark: "Bookmark", copy: "Copy link", copied: "Copied", tiff: "Full scan (TIFF)", prev: "Previous image", next: "Next image", turn: "Turn", zin: "Zoom in", zout: "Zoom out", slide: "Position on the reel",
		loading: "Loading …", failed: "The scan did not load: ", retry: "Click here to try again.", noreel: "There is no such reel.",
		unread: "This image has not been read yet.", alone: (a) => a === "checked" ? "People decided this" : a === "agreed_one_person" ? "Two models agree, both run by the project owner" : "Independent readers agree or further evidence decided", open: "not settled", unreadable: "unreadable", nothing: "nothing written there", empties: (n) => n === 1 ? "1 field where nothing was read" : `${n} fields where nothing was read`,
		books: (p) => `Address books for ${p}`,
		akte: "Denazification file, probably the same person", rkk: "File of the Reich Chamber of Culture, probably the same person", archive: { nrw: "State Archive of North Rhine-Westphalia", bw: "State Archive of Baden-Württemberg", sh: "State Archive of Schleswig-Holstein", bb: "State Archive of Brandenburg", be: "State Archive of Berlin", rkk: "Federal Archives" }, scan: "with scan", noscan: "catalogue entry", several: "about several people",
		fix: "Correct", fixname: (f) => `Correct: ${f}`, fixwhat: "What does the card say?", fixhint: "Exactly as written. If something was struck out, the new entry counts. The card changes once a second person agrees.",
		fixsave: "Suggest", fixunread: "Unreadable", fixnone: "Nothing written there", undecided: "correction suggested", same: "That is what it says already.", empty: "Type what the card says, or use one of the buttons.", notsaved: "Not saved: ",
		warn: "A card records a party membership, not what a person did, and any reading can be wrong.",
		localonly: "Your bookmarks and notes stay in this browser and are not sent to us. Save a copy as a file now and then.", nomarks: "No bookmarks yet.",
		export: "Save as file", import: "Load file", loaded: (n) => `${n} bookmarks loaded.`, badfile: "This is not a bookmark file.", full: "This browser did not save it: ",
		edit: "Edit", newmark: "New bookmark", editmark: "Edit bookmark", note: "Note", save: "Save", cancel: "Cancel", del: "Delete", page: "Image",
	},
	de: {
		title: "Karten durchsuchen", read: "Karten lesen", other: "English", find: "Suche", marks: "Lesezeichen",
		names: { nachname: "Nachname", vorname: "Vorname", geb_datum: "Geburtsdatum", geb_ort: "Geburtsort", beruf_stand: "Beruf", nsdap_mitgl_nr: "Mitgliedsnummer", nsdap_mitgl_nr_alt: "Ältere Nummer", aufn_beantragt: "Aufnahme beantragt", aufn_eingetr: "Eingetreten", wohnort: "Wohnort", strasse: "Straße", hausnummer: "Hausnummer", ortsgr: "Ortsgruppe", gau: "Gau", austritt: "Austritt, Ausschluss oder Streichung", wiedereintritt: "Wiedereintritt", wehrmacht: "Militärdienst", gestorben: "Gestorben" },
		form: { surname: "Nachname", first: "Vorname", born: "Geboren", number: "Mitgliedsnummer", place: "Ort (Geburtsort, Wohnort oder Ortsgruppe)" },
		go: "Suchen", more: "Mehr zeigen", searching: "Suche läuft …", none: "Keine geprüfte Karte gefunden.", count: (n, more) => more ? `Die ersten ${n} Treffer` : `${n} Treffer`,
		bad: { empty: "Füll mindestens ein Feld aus.", born: "Schreib das Geburtsdatum wie 1884, 7.1884 oder 30.7.1884." },
		scope: (n, reels) => `Die Suche umfasst ${n} Karten aus ${reels} von 5.443 Filmen. Fehlt hier jemand, heißt das noch nichts. Blättern kannst du in jedem Film.`,
		leads: "Ungeprüfte Einträge", leadsnote: "Aus dem Datensatz von Kern und Vanberg (CC0): Ein Modell hat jede Karte einmal gelesen, geprüft hat das niemand. Schau immer auf den Scan.", unchecked: "Ungeprüft. Ein Modell hat diese Karte einmal gelesen, für den Datensatz von Kern und Vanberg.",
		reel: "Film", image: "Bild", of: (n) => `von ${n}`, central: "Zentralkartei", local: "Ortsgruppenkartei",
		mark: "Lesezeichen", copy: "Link kopieren", copied: "Kopiert", tiff: "Voller Scan (TIFF)", prev: "Voriges Bild", next: "Nächstes Bild", turn: "Drehen", zin: "Vergrößern", zout: "Verkleinern", slide: "Stelle auf dem Film",
		loading: "Lädt …", failed: "Der Scan ließ sich nicht laden: ", retry: "Klick hier für einen neuen Versuch.", noreel: "Diesen Film gibt es nicht.",
		unread: "Dieses Bild ist noch nicht gelesen.", alone: (a) => a === "checked" ? "Menschen haben das entschieden" : a === "agreed_one_person" ? "Zwei Modelle stimmen überein, beide vom Projektinhaber betrieben" : "Unabhängige Lesungen stimmen überein oder weitere Belege haben entschieden", open: "nicht geklärt", unreadable: "unlesbar", nothing: "da steht nichts", empties: (n) => n === 1 ? "1 Feld, in dem nichts gelesen wurde" : `${n} Felder, in denen nichts gelesen wurde`,
		books: (p) => `Adressbücher für ${p}`,
		akte: "Entnazifizierungsakte, wahrscheinlich dieselbe Person", rkk: "Akte der Reichskulturkammer, wahrscheinlich dieselbe Person", archive: { nrw: "Landesarchiv Nordrhein-Westfalen", bw: "Landesarchiv Baden-Württemberg", sh: "Landesarchiv Schleswig-Holstein", bb: "Brandenburgisches Landeshauptarchiv", be: "Landesarchiv Berlin", rkk: "Bundesarchiv" }, scan: "mit Scan", noscan: "Verzeichniseintrag", several: "betrifft mehrere Personen",
		fix: "Korrigieren", fixname: (f) => `Korrigieren: ${f}`, fixwhat: "Was steht auf der Karte?", fixhint: "Genau wie geschrieben. Ist etwas durchgestrichen, zählt der neue Eintrag. Die Karte ändert sich, sobald eine zweite Person zustimmt.",
		fixsave: "Vorschlagen", fixunread: "Unlesbar", fixnone: "Da steht nichts", undecided: "Korrektur vorgeschlagen", same: "Das steht dort schon.", empty: "Schreib, was auf der Karte steht, oder nimm einen der Knöpfe.", notsaved: "Nicht gespeichert: ",
		warn: "Eine Karte belegt eine Parteimitgliedschaft, nicht was jemand getan hat, und jede Lesung kann falsch sein.",
		localonly: "Deine Lesezeichen und Notizen bleiben in diesem Browser und werden nicht an uns gesendet. Speichere ab und zu eine Kopie als Datei.", nomarks: "Noch keine Lesezeichen.",
		export: "Als Datei speichern", import: "Datei laden", loaded: (n) => `${n} Lesezeichen geladen.`, badfile: "Das ist keine Lesezeichen-Datei.", full: "Der Browser hat es nicht gespeichert: ",
		edit: "Ändern", newmark: "Neues Lesezeichen", editmark: "Lesezeichen ändern", note: "Notiz", save: "Speichern", cancel: "Abbrechen", del: "Löschen", page: "Bild",
	},
}[lang];
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const num = (n) => Number(n).toLocaleString(lang);

// --- texts ----------------------------------------------------------------------
document.documentElement.lang = lang;
$("home").href = lang === "de" ? "/de/" : "/";
$("read").href = `/review/?lang=${lang}`; $("read").textContent = T.read; $("lang").textContent = T.other;
$("tab-find").textContent = T.find; $("tab-marks").textContent = T.marks;
for (const l of document.querySelectorAll("#form label")) l.querySelector("span").textContent = T.form[l.querySelector("input").name];
for (const [id, t] of Object.entries({ go: T.go, more: T.more, "reel-l": T.reel, "no-l": T.image, mark: T.mark, copy: T.copy, tiff: T.tiff, "leads-t": T.leads, "leads-n": T.leadsnote, "leads-more": T.more, export: T.export, import: T.import, local: T.localonly, nl: T.note, ns: T.save, nc: T.cancel, nd: T.del, fl: T.fixwhat, fh: T.fixhint, fs: T.fixsave, fu: T.fixunread, fn: T.fixnone, fc: T.cancel })) $(id).textContent = t;
for (const [id, t] of Object.entries({ prev: T.prev, next: T.next, turn: T.turn, in: T.zin, out: T.zout, slide: T.slide })) { $(id).ariaLabel = t; $(id).title = t; }

// --- the scans --------------------------------------------------------------------
const BLOCK = 65_536; // as in the Worker
const REEL = /^A3340-MF(KL|OK)-[A-Z]+\d+([A-Z]|%60)?$/;

/** Reads a reel's PDF in blocks. Requests made at the same moment travel together. */
class Reel extends PDFDataRangeTransport {
	constructor(name, size, first) { super(size, first); this.name = name; this.size = size; this.wanted = []; this.stop = new AbortController(); }
	static async bytes(name, blocks, signal) {
		for (let turn = 0; ; turn++) {
			let r, why;
			try { r = await fetch(`/scan/${encodeURIComponent(name)}/${blocks.join()}`, { signal }); if (r.ok) return { size: +r.headers.get("X-Size"), data: new Uint8Array(await r.arrayBuffer()) }; why = `HTTP ${r.status}`; }
			catch (e) { if (signal?.aborted) throw e; why = e.message; }
			if (r?.status === 404) throw Error(T.noreel);
			if (turn === 2) throw Error(why);
			await new Promise((ok) => setTimeout(ok, 600 * 2 ** turn));
		}
	}
	requestDataRange(begin, end) {
		if (!this.wanted.length) setTimeout(() => this.send(), 4);
		this.wanted.push([begin, end]);
	}
	async send() {
		const wanted = this.wanted.splice(0), need = new Set();
		for (const [a, b] of wanted) for (let i = Math.floor(a / BLOCK); i * BLOCK < b; i++) need.add(i);
		const blocks = [...need].sort((a, b) => a - b), got = new Map();
		const parts = [];
		for (let i = 0; i < blocks.length; i += 32) parts.push(blocks.slice(i, i + 32));
		try {
			await Promise.all(parts.map(async (part) => {
				const { data } = await Reel.bytes(this.name, part, this.stop.signal);
				part.forEach((n, i) => got.set(n, data.subarray(i * BLOCK, (i + 1) * BLOCK)));
			}));
			for (const [a, b] of wanted) {
				const out = new Uint8Array(b - a);
				for (let i = Math.floor(a / BLOCK); i * BLOCK < b; i++) {
					const from = Math.max(a, i * BLOCK), to = Math.min(b, (i + 1) * BLOCK);
					out.set(got.get(i).subarray(from - i * BLOCK, to - i * BLOCK), from - a);
				}
				this.onDataRange(a, out);
			}
		} catch (e) { if (!this.stop.signal.aborted) this.broken?.(e); }
	}
	abort() { this.stop.abort(); }
}

let film = null; // { name, pages, pdf, failed } of the open reel
let at = { reel: "", image: 0, card: 0 };
const pictures = new Map(); // image number -> { url } of the open reel, oldest first
const KEEP = 60;

async function openReel(name) {
	const mine = { name, pages: 0, pdf: null, stop: () => {} };
	film?.stop();
	film = mine;
	for (const p of pictures.values()) URL.revokeObjectURL(p);
	pictures.clear(); busy.clear(); queue = [];
	const first = await Reel.bytes(name, [0]);
	if (film !== mine) return false;
	const source = new Reel(name, first.size, first.data);
	const broken = new Promise((_, no) => { source.broken = no; });
	broken.catch(() => {});
	mine.broken = broken;
	const task = getDocument({ range: source, rangeChunkSize: BLOCK, disableAutoFetch: true, disableStream: true, wasmUrl: "/view/pdfjs/", isEvalSupported: false });
	mine.stop = () => { source.abort(); task.destroy(); };
	mine.pdf = await Promise.race([task.promise, broken]);
	mine.pages = mine.pdf.numPages;
	return film === mine;
}

async function draw(reel, n) {
	const page = await Promise.race([reel.pdf.getPage(n), reel.broken]);
	const canvas = document.createElement("canvas"), viewport = page.getViewport({ scale: 1.5 });
	canvas.width = viewport.width; canvas.height = viewport.height;
	await Promise.race([page.render({ canvas, viewport }).promise, reel.broken]);
	page.cleanup();
	const blob = await new Promise((ok) => canvas.toBlob(ok, "image/jpeg", 0.92));
	canvas.width = 0;
	return URL.createObjectURL(blob);
}

let queue = [];
const busy = new Set();
/** The image on show comes first and alone, its neighbours follow two at a time, and images nobody looks at any more are dropped. */
function pump() {
	while (film?.pdf && busy.size < (pictures.has(at.image) ? 2 : 1) && queue.length) {
		const n = queue.shift(), reel = film;
		if (pictures.has(n) || busy.has(n)) continue;
		busy.add(n);
		draw(reel, n).then((url) => {
			if (film !== reel) return URL.revokeObjectURL(url);
			pictures.set(n, url);
			for (const [old, u] of pictures) { if (pictures.size <= KEEP) break; if (Math.abs(old - at.image) > 12) { URL.revokeObjectURL(u); pictures.delete(old); } }
			shown(n);
		}, (e) => { if (film === reel) { reel.failed = true; if (n === at.image) trouble(e); } }).finally(() => { if (film === reel) { busy.delete(n); pump(); } });
	}
}
function trouble(e) { $("state").textContent = `${T.failed}${e.message} ${e.message === T.noreel ? "" : T.retry}`; }

let timer = 0;
/** Go to an image. Everything on the page follows from here. */
async function go(reel, image, card = 0) {
	const other = reel !== film?.name || film.failed;
	if ($("fix").open && (reel !== at.reel || image !== at.image)) $("fix").close();
	at = { reel, image, card };
	if (other) {
		$("state").textContent = T.loading; $("img").hidden = true; $("strip").replaceChildren(); $("cards").replaceChildren(); $("of").textContent = "";
		labels();
		try { if (!await openReel(reel)) return; } catch (e) { if (at.reel === reel) { if (film) film.failed = true; trouble(e); } return; }
	}
	if (at.reel !== reel || !film.pages) return labels();
	at.image = Math.min(film.pages, Math.max(1, at.image === Infinity ? film.pages : at.image));
	labels();
	strip();
	if (pictures.has(at.image)) shown(at.image); else { $("state").textContent = T.loading; $("img").style.opacity = 0.35; }
	clearTimeout(timer);
	timer = setTimeout(() => { // while a key is held down nothing is loaded
		const near = [0, 1, -1, 2, -2, 3, -3, 4, -4].map((d) => at.image + d).filter((n) => n >= 1 && n <= film.pages);
		queue = near.filter((n) => !pictures.has(n));
		pump();
		cards();
	}, 120);
}
function labels() {
	$("reel").value = at.reel;
	$("no").value = Number.isFinite(at.image) ? at.image : "";
	if (film?.name === at.reel && film.pages) { $("of").textContent = `${T.of(num(film.pages))} · ${at.reel.includes("MFKL") ? T.central : T.local}`; $("slide").max = film.pages; $("slide").value = at.image; }
	$("prev").disabled = at.image <= 1 && !beside(-1); $("next").disabled = at.image >= film?.pages && !beside(1);
	if (!Number.isFinite(at.image)) return;
	const q = link(at.reel, at.image, at.card);
	history.replaceState(null, "", q);
	document.title = `${at.reel} · ${at.image} – ${T.title}`;
	$("lang").href = q.replace(`lang=${lang}`, `lang=${lang === "de" ? "en" : "de"}`);
	const folder = `https://nara-nsdap.s3.us-east-2.amazonaws.com/${at.reel.replace(/-[^-]*$/, "")}/${at.reel}/${at.reel}`;
	$("read").href = `/review/?lang=${lang}&from=${encodeURIComponent(key(at))}`;
	$("tiff").href = `${folder}-${String(at.image).padStart(5, "0")}.tif`;
	$("img").alt = `${at.reel}, ${T.image} ${at.image}`;
	for (const b of document.querySelectorAll(".list .open")) b.classList.toggle("here", b.dataset.key === key(at) || b.dataset.key === key({ ...at, card: 0 }));
	markButton();
}
const link = (reel, image, card) => `/view/?lang=${lang}&reel=${encodeURIComponent(reel)}&image=${image}${card ? `&card=${card}` : ""}`;

function strip() {
	const wide = Math.min(4, Math.max(1, Math.floor(($("film").clientWidth / 72 - 1) / 2)));
	const kids = [];
	for (let n = at.image - wide; n <= at.image + wide; n++) {
		if (n < 1 || n > film.pages) { kids.push(el("button", { type: "button", disabled: true, ariaHidden: "true", style: "visibility:hidden" })); continue; }
		const b = el("button", { type: "button", className: n === at.image ? "on" : "", onclick: () => go(at.reel, n) }, `${n}`);
		b.dataset.n = n;
		b.ariaLabel = `${T.image} ${n}`;
		if (pictures.has(n)) b.prepend(el("img", { src: pictures.get(n), alt: "" }));
		kids.push(b);
	}
	$("strip").replaceChildren(...kids);
}
function shown(n) {
	const b = $("strip").querySelector(`[data-n="${n}"]`);
	if (b && !b.querySelector("img")) b.prepend(el("img", { src: pictures.get(n), alt: "" }));
	if (n !== at.image) return;
	const img = $("img"), url = pictures.get(n);
	img.onload = () => { img.hidden = false; img.style.opacity = ""; $("state").textContent = ""; fit(); };
	if (img.src === url) img.onload(); else img.src = url;
}

/** One further or back, also across the end of a reel. */
let reels = [];
const beside = (d) => { const i = reels.indexOf(at.reel); return i < 0 ? undefined : reels[i + d]; };
function step(d) {
	if (!film?.pages) return;
	const n = at.image + d;
	if (n >= 1 && n <= film.pages) return go(at.reel, n);
	const other = Math.abs(d) === 1 && beside(d);
	if (other) go(other, d > 0 ? 1 : Infinity); else go(at.reel, n);
}

// --- what the cards say ---------------------------------------------------------------
const SETTLED = ["agreed", "agreed_one_person", "supported", "arbitrated", "checked"];
let asked = 0;
async function cards() {
	const mine = ++asked, { reel, image } = at;
	let list, undecided, leads = [];
	try {
		const r = await fetch(`/cards/${encodeURIComponent(reel)}/${image}`);
		if (!r.ok) throw Error();
		({ cards: list, undecided, leads = [] } = await r.json());
	} catch { list = []; }
	if (mine !== asked || at.reel !== reel || at.image !== image) return;
	if (!list.length) return $("cards").replaceChildren(el("p", { className: "dim", textContent: leads.length ? T.unchecked : T.unread }), ...leads.map((c) => el("article", { className: `card lead${c.card === at.card ? " on" : ""}` },
		el("h2", {}, leadTitle(c), el("button", { type: "button", textContent: `☆ ${T.mark}`, onclick: () => editMark({ reel, image, card: c.card, title: leadTitle(c) }) })),
		el("dl", {}, ...Object.keys(T.names).filter((f) => c.fields[f]).map((f) => el("div", {}, el("dt", { textContent: T.names[f] }), el("dd", { textContent: c.fields[f] })))))), ...(leads.length ? [el("p", { className: "dim", textContent: T.warn })] : []));
	$("cards").replaceChildren(...list.map((c) => el("article", { className: `card${c.card === at.card ? " on" : ""}` },
		el("h2", {}, title(c), el("button", { type: "button", textContent: `☆ ${T.mark}`, onclick: () => editMark({ reel, image, card: c.card, title: title(c) }) })),
		el("dl", {}, ...Object.keys(T.names).filter((f) => read(c, f)).map((f) => line(c, f, undecided))),
		...[c.files?.filter((a) => a.archive !== "rkk"), c.files?.filter((a) => a.archive === "rkk")].map((list, k) => list?.length ? el("p", { className: "akte" }, `${k ? T.rkk : T.akte}: `, ...list.flatMap((a, i) => [i ? " · " : "",
			akte(a)])) : ""),
		...(c.fields.wohnort?.[0] ? [el("p", { className: "akte" }, el("a", { href: `/books/?${new URLSearchParams({ lang, q: c.fields.wohnort[0] })}`, target: "_blank", rel: "noopener", textContent: T.books(c.fields.wohnort[0]) }))] : []),
		...((none) => none.length ? [el("details", {}, el("summary", { textContent: T.empties(none.length) }), el("dl", {}, ...none.map((f) => line(c, f, undecided))))] : [])(Object.keys(T.names).filter((f) => !read(c, f) && (c.fields[f] || !NOTES.includes(f)))))),
	el("p", { className: "dim", textContent: T.warn }));
	$("cards").scrollTop = 0;
}
/** Link to a file in an archive; some archives only give a signature to ask for. */
function akte(a) {
	const href = a.id ? `https://www.deutsche-digitale-bibliothek.de/item/${a.id}` : a.url;
	const textContent = `${T.archive[a.archive] ?? a.archive}${a.ref ? `, ${a.ref}` : ""} (${[a.scan ? T.scan : T.noscan, a.several && T.several].filter(Boolean).join(", ")})`;
	return href ? el("a", { href, target: "_blank", rel: "noopener", textContent }) : el("span", { textContent });
}
const NOTES = ["austritt", "wiedereintritt", "wehrmacht", "gestorben"]; // cards read earlier have no entry: nobody looked for these
const read = (c, f) => c.fields[f] && c.fields[f][1] !== "empty";
/** One field with its state and a way to correct it. */
function line(c, f, undecided) {
	const [value, status] = c.fields[f] ?? ["", "empty"], settled = SETTLED.includes(status), pending = undecided.some(([card, field]) => card === c.card && field === f);
	const says = settled && value ? value : status === "unreadable" ? T.unreadable : status === "empty" || settled ? T.nothing : T.open;
	const dd = el("dd", settled && value ? { title: T.alone(status) } : { className: "open-value" }, el("span", settled && value ? { className: "ok" } : {}, says), " ",
		el("button", { type: "button", className: "fix", title: T.fix, ariaLabel: T.fixname(T.names[f]), onclick: () => correct(c, f) }));
	if (pending) dd.append(el("small", { textContent: T.undecided }));
	return el("div", {}, el("dt", { textContent: T.names[f] }), dd);
}
const val = (c, f) => c.fields[f]?.[0] ?? "";
const title = (c) => [val(c, "nachname") || "?", val(c, "vorname")].filter(Boolean).join(", ");
const leadTitle = ({ fields: f }) => [f.nachname || "?", f.vorname].filter(Boolean).join(", ");

// --- corrections ---------------------------------------------------------------------------
let fixing = null;
function correct(c, field) {
	fixing = { reel: c.reel, frame: c.frame, card: c.card, field };
	$("ft").textContent = T.fixname(T.names[field]);
	$("fw").textContent = title(c);
	$("fixed").value = val(c, field); $("fm").textContent = "";
	$("fix").show(); // beside the scan, which can still be moved and zoomed
	 $("fixed").select();
}
async function suggest(value) {
	const what = fixing;
	for (const id of ["fs", "fu", "fn"]) $(id).disabled = true;
	try {
		await api("/api/correct", { ...what, value });
		if ($("fix").open && fixing === what) $("fix").close();
		if (at.reel === what.reel && at.image === what.frame) await cards();
	} catch (e) {
		if (e.status === 401) { if (await signIn(lang)) return suggest(value); }
		else $("fm").textContent = e.message === "same" ? T.same : T.notsaved + e.message;
	} finally { for (const id of ["fs", "fu", "fn"]) $(id).disabled = false; }
}
$("fixform").onsubmit = (e) => { e.preventDefault(); const v = $("fixed").value.trim(); if (v) suggest(v); else $("fm").textContent = T.empty; };
$("fu").onclick = () => suggest("[unclear]"); $("fn").onclick = () => suggest(""); $("fc").onclick = () => $("fix").close();
$("fix").onkeydown = (e) => { if (e.key === "Escape") $("fix").close(); };

// --- search ------------------------------------------------------------------------------
let query = "", hits = 0, searches = 0;
async function search(skip = 0) {
	const mine = ++searches;
	$("found").textContent = T.searching; $("more").hidden = true;
	if (!skip) { hits = 0; $("hits").replaceChildren(); }
	try {
		const r = await fetch(`/search?${query}${skip ? `&skip=${skip}` : ""}`), j = await r.json();
		if (mine !== searches) return;
		if (!r.ok) throw Error(T.bad[j.error] ?? j.error);
		hits += j.hits.length;
		$("hits").append(...j.hits.map((c) => item({ reel: c.reel, image: c.frame, card: c.card }, title(c),
			[val(c, "geb_datum") && `* ${val(c, "geb_datum")}`, val(c, "geb_ort"), val(c, "ortsgr") || val(c, "wohnort"), val(c, "nsdap_mitgl_nr") && `Nr. ${val(c, "nsdap_mitgl_nr")}`].filter(Boolean).join(" · "))));
		$("found").textContent = hits ? T.count(num(hits), j.more) : T.none;
		$("more").hidden = !j.more;
	} catch (e) { if (mine === searches) $("found").textContent = e.message; }
}
/** Below our own hits: entries of the Kern & Vanberg dataset, which nobody checked. */
let passed = 0, questions = 0;
async function searchLeads(skip = 0) {
	const mine = ++questions;
	$("leads-more").hidden = true;
	if (!skip) { passed = 0; $("leads").hidden = true; $("leadlist").replaceChildren(); }
	try {
		const r = await fetch(`/leads?${query}${skip ? `&skip=${skip}` : ""}`);
		if (!r.ok) return; // our own search says what is wrong with the question
		const j = await r.json();
		if (mine !== questions) return;
		passed = skip + j.seen;
		$("leadlist").append(...j.hits.map(({ fields: f, ...c }) => item({ reel: c.reel, image: c.frame, card: c.card }, leadTitle({ fields: f }),
			[f.geb_datum && `* ${f.geb_datum}`, f.geb_ort, f.ortsgr || f.wohnort, f.nsdap_mitgl_nr && `Nr. ${f.nsdap_mitgl_nr}`].filter(Boolean).join(" · "))));
		$("leads").hidden = !$("leadlist").children.length && !j.more;
		$("leads-more").hidden = !j.more;
	} catch {} // only an addition
}
function item(place, name, below, ...rest) {
	const b = el("button", { type: "button", className: "open", onclick: () => { go(place.reel, place.image, place.card); if (innerWidth <= 820) $("bar").scrollIntoView({ behavior: "smooth" }); } }, el("strong", { textContent: name }), el("small", { textContent: below }), ...rest);
	b.dataset.key = key(place);
	b.classList.toggle("here", b.dataset.key === key(at));
	return el("li", {}, b);
}
$("form").onsubmit = (e) => {
	e.preventDefault();
	query = new URLSearchParams([...new FormData($("form"))].filter(([, v]) => v.trim())).toString();
	if (query) { search(); searchLeads(); } else $("found").textContent = T.bad.empty;
};
$("more").onclick = () => search(hits);
$("leads-more").onclick = () => searchLeads(passed);

// --- bookmarks: only in this browser --------------------------------------------------------
const STORE = "kartei-bookmarks";
const key = (m) => `${m.reel}/${m.image}/${m.card || 0}`;
const good = (m) => m && REEL.test(m.reel) && Number.isInteger(m.image) && m.image > 0 && Number.isInteger(m.card) && m.card >= 0 && typeof m.title === "string" && typeof m.note === "string" && Number.isFinite(m.at);
function marks() {
	try { const a = JSON.parse(localStorage.getItem(STORE)); return Array.isArray(a) ? a.filter(good) : []; } catch { return []; }
}
function keep(list) {
	try { localStorage.setItem(STORE, JSON.stringify(list)); $("marknote").textContent = ""; } catch (e) { $("marknote").textContent = T.full + e.message; tab("marks"); }
	listMarks();
}
function listMarks() {
	const list = marks().sort((a, b) => b.at - a.at);
	$("tab-marks").textContent = list.length ? `${T.marks} (${num(list.length)})` : T.marks;
	$("export").disabled = !list.length;
	$("marklist").replaceChildren(...(list.length ? list.map((m) => {
		const li = item(m, m.title || `${T.page} ${m.image}`, `${m.reel} · ${T.image} ${m.image}`, el("em", { textContent: m.note }));
		li.append(el("button", { type: "button", className: "edit", textContent: T.edit, onclick: () => editMark(m) }));
		return li;
	}) : [el("li", { className: "dim", textContent: T.nomarks })]));
	markButton();
}
function markButton() { const has = marks().some((m) => m.reel === at.reel && m.image === at.image); $("mark").textContent = `${has ? "★" : "☆"} ${T.mark}`; }
let editing = null;
function editMark(m) {
	const old = marks().find((x) => key(x) === key(m));
	editing = old ?? { ...m, note: "" };
	$("nt").textContent = old ? T.editmark : T.newmark;
	$("nw").textContent = `${editing.title ? `${editing.title} · ` : ""}${m.reel} · ${T.image} ${m.image}`;
	$("text").value = editing.note; $("nd").hidden = !old;
	$("note").showModal(); $("text").focus();
}
$("noteform").onsubmit = () => { keep([...marks().filter((x) => key(x) !== key(editing)), { ...editing, note: $("text").value.trim(), at: Date.now() }]); };
$("nc").onclick = () => $("note").close();
$("nd").onclick = () => { keep(marks().filter((x) => key(x) !== key(editing))); $("note").close(); };
$("text").onkeydown = (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) $("noteform").requestSubmit(); };
$("mark").onclick = () => { if (Number.isFinite(at.image)) editMark({ reel: at.reel, image: at.image, card: 0, title: "" }); };
$("export").onclick = () => {
	const url = URL.createObjectURL(new Blob([JSON.stringify({ kartei_bookmarks: 1, bookmarks: marks() }, null, 1)], { type: "application/json" }));
	el("a", { href: url, download: `kartei-bookmarks-${new Date().toISOString().slice(0, 10)}.json` }).click();
	setTimeout(() => URL.revokeObjectURL(url), 10_000);
};
$("import").onclick = () => $("file").click();
$("file").onchange = async () => {
	const f = $("file").files[0];
	$("file").value = "";
	if (!f) return;
	try {
		const got = JSON.parse(await f.text()).bookmarks.filter(good).map(({ reel, image, card, title, note, at }) => ({ reel, image, card, title: title.slice(0, 300), note: note.slice(0, 5000), at }));
		const all = new Map(marks().map((m) => [key(m), m]));
		for (const m of got) if (!(all.get(key(m))?.at >= m.at)) all.set(key(m), m); // the newer note wins
		keep([...all.values()]);
		$("marknote").textContent ||= T.loaded(num(got.length));
	} catch { $("marknote").textContent = T.badfile; }
};
addEventListener("storage", (e) => { if (e.key === STORE) listMarks(); }); // another tab

// --- moving and zooming ------------------------------------------------------------------------
const view = $("view"), img = $("img"), fingers = new Map();
let z = 1, x = 0, y = 0, turned = 0, fitted = 1, swipe = null;
const size = () => (turned % 2 ? [img.naturalHeight, img.naturalWidth] : [img.naturalWidth, img.naturalHeight]);
function place() {
	const w = img.naturalWidth, h = img.naturalHeight, [a, b] = [[0, 0], [h, 0], [w, h], [0, w]][turned];
	img.style.transform = `translate(${x}px,${y}px) scale(${z}) translate(${a}px,${b}px) rotate(${turned * 90}deg)`;
}
function fit() {
	const [w, h] = size();
	if (!w || !view.clientHeight) return;
	z = fitted = Math.min(view.clientWidth / w, view.clientHeight / h);
	x = (view.clientWidth - w * z) / 2; y = (view.clientHeight - h * z) / 2;
	place();
}
function zoom(by, px = view.clientWidth / 2, py = view.clientHeight / 2) {
	const k = Math.min(8, Math.max(fitted * 0.5, z * by)) / z;
	x = px - (px - x) * k; y = py - (py - y) * k; z *= k;
	place();
}
view.addEventListener("wheel", (e) => { e.preventDefault(); const r = view.getBoundingClientRect(); zoom(Math.exp(-e.deltaY * 0.0015), e.clientX - r.left, e.clientY - r.top); }, { passive: false });
view.onpointerdown = (e) => {
	if (e.target.closest("button")) return;
	fingers.set(e.pointerId, [e.clientX, e.clientY]); view.setPointerCapture(e.pointerId);
	swipe = e.pointerType !== "mouse" && fingers.size === 1 && z <= fitted * 1.02 ? [e.clientX, e.clientY] : null;
};
view.onpointermove = (e) => {
	const old = fingers.get(e.pointerId);
	if (!old) return;
	const spot = [e.clientX, e.clientY], other = [...fingers].find(([id]) => id !== e.pointerId)?.[1];
	if (other) {
		const r = view.getBoundingClientRect(), far = (p) => Math.hypot(p[0] - other[0], p[1] - other[1]);
		zoom(far(spot) / Math.max(1, far(old)), (spot[0] + other[0]) / 2 - r.left, (spot[1] + other[1]) / 2 - r.top);
	} else { x += spot[0] - old[0]; if (!swipe) y += spot[1] - old[1]; place(); }
	fingers.set(e.pointerId, spot);
};
view.onpointerup = view.onpointercancel = (e) => {
	fingers.delete(e.pointerId);
	if (!swipe || fingers.size) return;
	const d = e.clientX - swipe[0];
	swipe = null;
	if (e.type === "pointerup" && Math.abs(d) > 60) step(d < 0 ? 1 : -1); else fit();
};
view.ondblclick = (e) => { if (!e.target.closest("button")) fit(); };
$("in").onclick = () => zoom(1.4); $("out").onclick = () => zoom(1 / 1.4);
$("turn").onclick = () => { turned = (turned + 1) % 4; fit(); };
$("prev").onclick = () => step(-1); $("next").onclick = () => step(1);
$("state").onclick = () => { if (film?.failed) go(at.reel, at.image, at.card); };
let rolled = 0;
$("strip").addEventListener("wheel", (e) => { e.preventDefault(); rolled += e.deltaY || e.deltaX; if (Math.abs(rolled) >= 50) { step(Math.sign(rolled)); rolled = 0; } }, { passive: false });
new ResizeObserver(() => { fit(); if (film?.pages) strip(); }).observe(view);

$("slide").oninput = () => { $("no").value = $("slide").value; };
$("slide").onchange = () => go(at.reel, +$("slide").value);
$("no").onchange = () => { const n = parseInt($("no").value, 10); if (n > 0) go(at.reel, n); else labels(); };
$("reel").onchange = () => {
	const typed = $("reel").value.trim().toUpperCase().replace("`", "%60"), name = reels.find((r) => r === typed) ?? reels.find((r) => typed && r.endsWith(`-${typed}`));
	if (name) go(name, 1); else { $("state").textContent = T.noreel; $("reel").value = at.reel; }
};
$("reel").onfocus = () => $("reel").select(); $("no").onfocus = () => $("no").select();
$("copy").onclick = async () => {
	try { await navigator.clipboard.writeText(new URL(link(at.reel, at.image, at.card), location.origin).href); $("copy").textContent = T.copied; setTimeout(() => { $("copy").textContent = T.copy; }, 1500); } catch {}
};
addEventListener("keydown", (e) => {
	if (e.ctrlKey || e.metaKey || e.altKey || document.querySelector("dialog[open]") || /^(INPUT|TEXTAREA)$/.test(e.target.tagName)) return;
	const act = { ArrowRight: () => step(1), ArrowLeft: () => step(-1), PageDown: () => step(10), PageUp: () => step(-10), Home: () => go(at.reel, 1), End: () => go(at.reel, Infinity),
		"+": () => zoom(1.4), "-": () => zoom(1 / 1.4), 0: fit, r: () => $("turn").click(), b: () => $("mark").click(), "/": () => { tab("find"); $("form").surname.focus(); } }[e.key];
	if (act) { e.preventDefault(); act(); }
});

function tab(name) { for (const t of ["find", "marks"]) { $(t).hidden = t !== name; $(`tab-${t}`).ariaSelected = String(t === name); } }
$("tab-find").onclick = () => tab("find"); $("tab-marks").onclick = () => tab("marks");

// --- start --------------------------------------------------------------------------------------
tab("find");
listMarks();
const start = REEL.test(params.get("reel") ?? "") ? params.get("reel") : "A3340-MFOK-G0025"; // the first finished reel
go(start, Math.max(1, parseInt(params.get("image"), 10) || (start === params.get("reel") ? 1 : 10)), Math.max(0, parseInt(params.get("card"), 10) || 0));
fetch("/view/reels.txt").then((r) => r.text()).then((t) => {
	reels = t.trim().split("\n");
	$("reels").append(...reels.map((r) => el("option", { value: r })));
	labels();
});
fetch("/data/info.json").then((r) => r.json()).then((i) => { $("scope").textContent = T.scope(num(i.cards), num(i.reels)); }).catch(() => {});
