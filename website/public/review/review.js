const wanted = new URLSearchParams(location.search).get("lang") ?? navigator.language;
const lang = wanted.startsWith("de") ? "de" : "en";
const T = {
	en: {
		title: "Read cards", names: { nachname: "Surname", vorname: "First name", geb_datum: "Birth date", nsdap_mitgl_nr: "Member number" },
		tips: { nachname: "If a name was struck out, the new one counts.", vorname: "Exactly as written, also abbreviations and titles.", geb_datum: "If it was corrected, the new date counts.", nsdap_mitgl_nr: "If a number was struck out, the new one counts." },
		place: ["Upper card", "Lower card", "Third card", "Fourth card"], film: (a, b) => `On the film this card lies between ${a} and ${b}.`,
		hint: "Scroll to zoom, drag to move, double-click to reset", zin: "Zoom in", zout: "Zoom out", alt: "Scanned card",
		else: "Something else", save: "Save", unclear: "Unreadable", empty: "Nothing written there", gone: "This is not a card front", back: "Back", pass: "Pass this card on",
		yours: "Your answer: ", none: "nothing written there", unread: "unreadable", is_gone: "not a card front",
		odd: (v) => `"${v}" looks unusual. Look again, then choose it once more to keep it.`, type: "Type what the card says, or use one of the buttons.",
		done: "Nothing is open right now.", more: "New cards appear when more reels have been read. Thank you!", failed: "Not saved: ", load: "Could not load a card: ", settled: "This card is settled already, so your change was not saved.",
		signin: "Sign in", signout: "Sign out", other: "Deutsch",
		lt: "Sign in with GitHub to save answers", lp: "Your answers are published under CC0, so anyone may use them. Your GitHub name appears next to them. We only read your public GitHub profile.",
		go: "Agree and get a code", cancel: "Not now", github: "Open GitHub", code: "Open GitHub and enter this code there. This page notices by itself when you are done.", expired: "The code ran out or was refused. Please try again.", closed: "Sign-in is not open yet. Until then you can only look around.",
	},
	de: {
		title: "Karten lesen", names: { nachname: "Nachname", vorname: "Vorname", geb_datum: "Geburtsdatum", nsdap_mitgl_nr: "Mitgliedsnummer" },
		tips: { nachname: "Ist ein Name durchgestrichen, zählt der neue.", vorname: "Genau wie geschrieben, auch Abkürzungen und Titel.", geb_datum: "Wurde es korrigiert, zählt das neue Datum.", nsdap_mitgl_nr: "Ist eine Nummer durchgestrichen, zählt die neue." },
		place: ["Obere Karte", "Untere Karte", "Dritte Karte", "Vierte Karte"], film: (a, b) => `Auf dem Film liegt diese Karte zwischen ${a} und ${b}.`,
		hint: "Scrollen zum Zoomen, Ziehen zum Verschieben, Doppelklick setzt zurück", zin: "Vergrößern", zout: "Verkleinern", alt: "Gescannte Karte",
		else: "Etwas anderes", save: "Speichern", unclear: "Unlesbar", empty: "Da steht nichts", gone: "Das ist keine Kartenvorderseite", back: "Zurück", pass: "Karte weitergeben",
		yours: "Deine Antwort: ", none: "da steht nichts", unread: "unlesbar", is_gone: "keine Kartenvorderseite",
		odd: (v) => `„${v}“ sieht ungewöhnlich aus. Sieh noch einmal hin und wähle es erneut, wenn es stimmt.`, type: "Schreib, was auf der Karte steht, oder nimm einen der Knöpfe.",
		done: "Gerade ist nichts offen.", more: "Neue Karten kommen, sobald weitere Filme gelesen sind. Danke!", failed: "Nicht gespeichert: ", load: "Es ließ sich keine Karte laden: ", settled: "Diese Karte ist schon geklärt, deine Änderung wurde nicht gespeichert.",
		signin: "Anmelden", signout: "Abmelden", other: "English",
		lt: "Zum Speichern mit GitHub anmelden", lp: "Deine Antworten werden unter CC0 veröffentlicht, alle dürfen sie also nutzen. Dein GitHub-Name steht dabei. Wir lesen nur dein öffentliches GitHub-Profil.",
		go: "Zustimmen und Code holen", cancel: "Jetzt nicht", github: "GitHub öffnen", code: "Öffne GitHub und gib dort diesen Code ein. Diese Seite merkt von selbst, wenn du fertig bist.", expired: "Der Code ist abgelaufen oder wurde abgelehnt. Bitte versuch es noch einmal.", closed: "Die Anmeldung ist noch nicht offen. Bis dahin kannst du dich nur umsehen.",
	},
}[lang];
const ORDER = Object.keys(T.names);
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };

async function api(path, body) {
	const r = await fetch(path, body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
	const j = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
	if (!r.ok) throw Object.assign(Error(j.error), { status: r.status });
	return Object.assign(j, { status: r.status });
}

// --- texts ------------------------------------------------------------------
document.documentElement.lang = lang;
document.title = T.title;
$("home").href = lang === "de" ? "/de/" : "/";
Object.assign($("lang"), { href: `?lang=${lang === "de" ? "en" : "de"}`, textContent: T.other });
$("hint").textContent = T.hint; $("img").alt = T.alt; $("in").ariaLabel = T.zin; $("out").ariaLabel = T.zout;
for (const [id, k] of [["unclear", "U"], ["empty", "0"], ["back", "B"], ["pass", "N"], ["else", "E"], ["save"], ["gone"]]) $(id).replaceChildren(...(k ? [el("kbd", { textContent: k })] : []), T[id]);
for (const id of ["lt", "lp", "go", "cancel", "github"]) $(id).textContent = T[id];

// --- questions ----------------------------------------------------------------
let me = null, steps = [], at = -1, busy = false, odd = null, shown = "", afterLogin = null;
const now = () => steps[at];
const given = (s) => s.image.mine.find((a) => a.card === s.card && (a.field === s.field || a.field === ""));
const say = (a) => a.field === "" ? T.is_gone : a.value === "" ? T.none : a.value === "[unclear]" ? T.unread : a.value;
/** Not wrong for sure, but worth a second look: under 18 in 1945, very old, or too many digits. */
function strange(field, v) {
	if (field === "nsdap_mitgl_nr") return v.replace(/\D/g, "").length > 8;
	if (field !== "geb_datum") return false;
	const y = /(\d{4}|\d{2})\D*$/.exec(v)?.[1];
	if (!y) return true;
	const year = y.length === 4 ? +y : +y > 27 ? 1800 + +y : 1900 + +y;
	return year > 1927 || year < 1840;
}

function draw() {
	const s = now(), over = !s;
	for (const id of ["form", "zoom", "pass"]) $(id).hidden = over;
	$("back").disabled = at <= 0;
	$("choices").replaceChildren(); $("msg").textContent = "";
	if (over) { $("ask").textContent = T.done; $("more").textContent = T.more; $("img").hidden = true; shown = ""; return; }
	const card = s.image.cards[s.card], a = given(s), choices = card.fields[s.field].choices.slice(0, 9);
	odd = null;
	$("ask").textContent = `${s.image.cards.length > 1 ? `${T.place[s.card]}: ` : ""}${T.names[s.field]}?`;
	$("more").textContent = (s.field === "nachname" && card.film ? `${T.film(...card.film)} ` : "") + T.tips[s.field];
	$("choices").append(...choices.map((v, i) => el("button", { type: "button", className: a?.field && a.value === v ? "on" : "", onclick: () => answer(v) }, el("kbd", { textContent: i + 1 }), v)));
	$("own").value = a?.field && a.value !== "[unclear]" && !choices.includes(a.value) ? a.value : "";
	if (a) $("msg").textContent = T.yours + say(a);
	document.activeElement?.blur();
	$("img").hidden = false;
	if (shown === s.image.id) return fit();
	shown = s.image.id;
	$("img").style.visibility = "hidden";
	$("img").onload = () => { $("img").style.visibility = ""; fit(); };
	$("img").src = `/card/${encodeURIComponent(shown)}`;
}

async function load() {
	try {
		const r = await api("/review/next");
		who(r.handle);
		if (r.image) {
			const fresh = r.image.cards.flatMap((c, card) => ORDER.filter((f) => c.fields[f]?.open).map((field) => ({ image: r.image, card, field })));
			const first = steps.length + Math.max(0, fresh.findIndex((s) => !given(s)));
			steps.push(...fresh);
			at = first;
		} else at = steps.length;
		draw();
	} catch (e) { $("msg").textContent = T.load + e.message; }
}

async function next() {
	do at++; while (now() && given(now()));
	if (now()) draw(); else await load();
}

async function answer(value, field = now()?.field) {
	const s = now();
	if (busy || !s) return;
	if (field && value && value !== "[unclear]" && strange(field, value) && odd !== value) { odd = value; $("msg").textContent = T.odd(value); return; }
	if (!me) return signIn(() => answer(value, field));
	busy = true;
	try {
		await api(`/api/review/${encodeURIComponent(s.image.id)}`, { card: s.card, field, value });
		const mine = s.image.mine.filter((a) => a.card !== s.card || (field && a.field && a.field !== field));
		s.image.mine = [...mine, { card: s.card, field, value }];
		await next();
	} catch (e) {
		if (e.status === 401) { who(null); signIn(() => answer(value, field)); }
		else if (e.status === 409) { while (now()?.image === s.image) at++; if (now()) draw(); else await load(); $("msg").textContent = T.settled; }
		else $("msg").textContent = T.failed + e.message;
	} finally { busy = false; }
}

async function pass() {
	const s = now();
	if (busy || !s) return;
	busy = true;
	try {
		if (me) await api(`/api/review/${encodeURIComponent(s.image.id)}`, { pass: true });
		while (now()?.image === s.image) at++;
		if (now()) draw(); else await load();
	} catch (e) {
		if (e.status === 409) await load(); else $("msg").textContent = T.failed + e.message;
	} finally { busy = false; }
}

// --- sign-in ------------------------------------------------------------------
let attempt = 0;
function who(handle) { me = handle; $("who").textContent = handle ?? ""; $("sign").textContent = handle ? T.signout : T.signin; }
function signIn(then = null) {
	afterLogin = then; attempt++;
	$("go").hidden = false; $("go").disabled = false; $("github").hidden = $("codebox").hidden = true; $("lp").textContent = T.lp; $("lm").textContent = "";
	if (!$("login").open) $("login").showModal();
}
$("go").onclick = async () => {
	const mine = ++attempt;
	$("go").disabled = true;
	try {
		const s = await api("/auth/start", { agree_cc0: true });
		if (new URL(s.url).origin !== "https://github.com") throw Error("GitHub");
		$("go").hidden = true; $("github").hidden = $("codebox").hidden = false;
		$("code").textContent = s.user_code; $("github").href = s.url; $("lp").textContent = T.code;
		for (let wait = s.interval || 5; ;) {
			await new Promise((r) => setTimeout(r, wait * 1000));
			if (mine !== attempt) return;
			const r = await api("/auth/finish", { device_code: s.device_code, agree_cc0: true, web: true });
			if (r.handle) { who(r.handle); break; }
			if (r.waiting === "slow_down") wait += 5;
			else if (r.waiting !== "authorization_pending") { signIn(afterLogin); $("lm").textContent = T.expired; return; }
		}
		const then = afterLogin;
		$("login").close();
		if (then) then(); else { while (now()) at++; await load(); }
	} catch (e) { $("lm").textContent = e.status === 503 ? T.closed : e.message; $("go").disabled = false; }
};
$("cancel").onclick = () => $("login").close();
$("login").addEventListener("close", () => { attempt++; });
$("sign").onclick = async () => {
	if (!me) return signIn();
	try { await api("/api/signout", {}); who(null); } catch (e) { $("msg").textContent = e.message; }
};

// --- looking at the card --------------------------------------------------------
let z = 1, x = 0, y = 0;
const view = $("view"), img = $("img"), fingers = new Map();
const place = () => { img.style.transform = `translate(${x}px,${y}px) scale(${z})`; };
function fit() {
	const s = now();
	if (!s || !img.naturalWidth) return;
	const [a, b, c, d] = s.image.cards[s.card].view ?? [0, 0, 1, 1], w = img.naturalWidth, h = img.naturalHeight;
	z = Math.min(view.clientWidth / ((c - a) * w), view.clientHeight / ((d - b) * h));
	x = (view.clientWidth - (a + c) * w * z) / 2; y = (view.clientHeight - (b + d) * h * z) / 2;
	place();
}
function zoom(by, px = view.clientWidth / 2, py = view.clientHeight / 2) {
	const k = Math.min(6, Math.max(0.1, z * by)) / z;
	x = px - (px - x) * k; y = py - (py - y) * k; z *= k;
	place();
}
view.addEventListener("wheel", (e) => { e.preventDefault(); const r = view.getBoundingClientRect(); zoom(Math.exp(-e.deltaY * 0.0015), e.clientX - r.left, e.clientY - r.top); }, { passive: false });
view.onpointerdown = (e) => { if (e.target.closest("button")) return; fingers.set(e.pointerId, [e.clientX, e.clientY]); view.setPointerCapture(e.pointerId); };
view.onpointermove = (e) => {
	const old = fingers.get(e.pointerId);
	if (!old) return;
	const spot = [e.clientX, e.clientY], other = [...fingers].find(([id]) => id !== e.pointerId)?.[1];
	if (other) {
		const r = view.getBoundingClientRect(), far = (p) => Math.hypot(p[0] - other[0], p[1] - other[1]);
		zoom(far(spot) / Math.max(1, far(old)), (spot[0] + other[0]) / 2 - r.left, (spot[1] + other[1]) / 2 - r.top);
	} else { x += spot[0] - old[0]; y += spot[1] - old[1]; place(); }
	fingers.set(e.pointerId, spot);
};
view.onpointerup = view.onpointercancel = (e) => fingers.delete(e.pointerId);
view.ondblclick = (e) => { if (!e.target.closest("button")) fit(); };
$("in").onclick = () => zoom(1.4); $("out").onclick = () => zoom(1 / 1.4);
addEventListener("resize", fit);

// --- buttons and keys --------------------------------------------------------------
$("form").onsubmit = (e) => { e.preventDefault(); const v = $("own").value.trim(); if (v) answer(v); else $("msg").textContent = T.type; };
$("unclear").onclick = () => answer("[unclear]"); $("empty").onclick = () => answer(""); $("gone").onclick = () => answer("no_card", "");
$("back").onclick = () => { if (at > 0) { at--; draw(); } };
$("pass").onclick = pass;
addEventListener("keydown", (e) => {
	if (e.ctrlKey || e.metaKey || e.altKey || e.repeat || $("login").open) return;
	if (e.target.tagName === "INPUT") { if (e.key === "Escape") e.target.blur(); return; }
	const k = e.key.toLowerCase(), b = /^[1-9]$/.test(k) && $("choices").children[k - 1];
	const act = b ? () => b.click() : { 0: () => $("empty").click(), u: () => $("unclear").click(), b: () => $("back").click(), n: () => $("pass").click(), e: () => $("own").focus() }[k];
	if (act) { e.preventDefault(); act(); }
});
who(null);
load();
