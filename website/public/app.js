// Fills in the live numbers. Without them the page still explains everything.
const lang = document.documentElement.lang, $ = (id) => document.getElementById(id);
const n = (x) => x.toLocaleString(lang);
const T = lang === "de"
	? { nobody: "Noch macht niemand mit. Du könntest die erste Person sein." }
	: { nobody: "No contributors yet. You could be the first." };

fetch("/stats.json").then((r) => (r.ok ? r.json() : Promise.reject(r.status))).then((s) => {
	const all = s.frames_agreed + s.frames_waiting;
	for (const [id, value] of Object.entries({ agreed: s.frames_agreed, total: all, review: s.images_to_review, reels: s.reels_prepared, people: s.board.length })) $(id).textContent = n(value);
	$("fill").style.width = `${all ? (100 * s.frames_agreed) / all : 0}%`;
	$("closed").hidden = s.sign_in;
	const body = $("board");
	for (const p of s.board.slice(0, 20)) {
		const row = body.insertRow();
		row.insertCell().textContent = p.handle; // names come from outside: text only, never HTML
		for (const v of [p.reviewed, p.groups, p.reels]) row.insertCell().textContent = n(v);
	}
	if (!s.board.length) $("nobody").textContent = T.nobody;
	$("contributors").hidden = !s.board.length;
	$("numbers").hidden = false;
}).catch(() => { $("offline").hidden = false; });

fetch("/data/info.json").then((r) => (r.ok ? r.json() : Promise.reject(r.status))).then((d) => {
	$("cards").textContent = n(d.cards);
	$("images").textContent = n(d.images);
	$("made").textContent = new Date(`${d.made}T12:00`).toLocaleDateString(lang, { dateStyle: "long" });
	$("download").hidden = false;
}).catch(() => {});
