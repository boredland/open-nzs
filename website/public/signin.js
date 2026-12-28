/** Sign-in with GitHub, for the review page and the viewer. */
const TEXTS = {
	en: {
		lt: "Sign in with GitHub to save answers", lp: "Your answers are published under CC0, so anyone may use them. Your GitHub name appears next to them. We only read your public GitHub profile.",
		go: "Agree and get a code", cancel: "Not now", github: "Open GitHub", code: "Open GitHub and enter this code there. This page notices by itself when you are done.", expired: "The code ran out or was refused. Please try again.", closed: "Sign-in is not open yet. Until then you can only look around.",
	},
	de: {
		lt: "Zum Speichern mit GitHub anmelden", lp: "Deine Antworten werden unter CC0 veröffentlicht, alle dürfen sie also nutzen. Dein GitHub-Name steht dabei. Wir lesen nur dein öffentliches GitHub-Profil.",
		go: "Zustimmen und Code holen", cancel: "Jetzt nicht", github: "GitHub öffnen", code: "Öffne GitHub und gib dort diesen Code ein. Diese Seite merkt von selbst, wenn du fertig bist.", expired: "Der Code ist abgelaufen oder wurde abgelehnt. Bitte versuch es noch einmal.", closed: "Die Anmeldung ist noch nicht offen. Bis dahin kannst du dich nur umsehen.",
	},
};

export async function api(path, body) {
	const r = await fetch(path, body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
	const j = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
	if (!r.ok) throw Object.assign(Error(j.error), { status: r.status });
	return Object.assign(j, { status: r.status });
}

/** Shows the dialog. Gives the GitHub name, or null if the person changed their mind. */
export function signIn(lang) {
	const T = TEXTS[lang], el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
	const text = el("p", { id: "lp", textContent: T.lp }), code = el("output", { id: "code" }), box = el("p", { hidden: true }, code), note = el("p", { id: "lm", role: "status" });
	const go = el("button", { type: "button", id: "go-sign", className: "primary", textContent: T.go }), cancel = el("button", { type: "button", textContent: T.cancel });
	const github = el("a", { id: "github", className: "primary", target: "_blank", rel: "noopener", hidden: true, textContent: T.github });
	const dialog = el("dialog", { id: "login" }, el("h2", { textContent: T.lt }), text, box, note, el("div", { className: "line" }, go, github, cancel));
	document.body.append(dialog);
	return new Promise((done) => {
		let handle = null, open = true;
		const reset = (why) => { go.hidden = go.disabled = false; github.hidden = box.hidden = true; text.textContent = T.lp; note.textContent = why; };
		go.onclick = async () => {
			go.disabled = true; note.textContent = "";
			try {
				const s = await api("/auth/start", { agree_cc0: true });
				if (new URL(s.url).origin !== "https://github.com") throw Error("GitHub");
				go.hidden = true; github.hidden = box.hidden = false;
				code.textContent = s.user_code; github.href = s.url; text.textContent = T.code;
				for (let wait = s.interval || 5; ;) {
					await new Promise((r) => setTimeout(r, wait * 1000));
					if (!open) return;
					const r = await api("/auth/finish", { device_code: s.device_code, agree_cc0: true, web: true });
					if (r.handle) { handle = r.handle; return dialog.close(); }
					if (r.waiting === "slow_down") wait += 5;
					else if (r.waiting !== "authorization_pending") return reset(T.expired);
				}
			} catch (e) { reset(e.status === 503 ? T.closed : e.message); }
		};
		cancel.onclick = () => dialog.close();
		dialog.onclose = () => { open = false; dialog.remove(); done(handle); };
		dialog.showModal();
	});
}
