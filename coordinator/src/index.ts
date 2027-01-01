import script from "../../client/src/kartei/script.json";
import { Hono } from "hono";
import type { Env, FrameRef, Kind, User } from "./hub";
import { BACKUP, fail } from "./hub";
import { getCookie, setCookie } from "hono/cookie";
import type { Context } from "hono";
import { join } from "./pages";
import { leadsOn, searchLeads } from "./leads";
import { REEL, isFiles, load, onImage, search } from "./search";
import { CORE, FIELDS, clean, isCrop } from "./validate";

export { Hub } from "./hub";

const app = new Hono<{ Bindings: Env; Variables: { user: User } }>();
const hub = (env: Env) => env.HUB.get(env.HUB.idFromName("hub"));

async function sha256(text: string): Promise<string> {
	const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
	return Array.from(new Uint8Array(d), (b) => b.toString(16).padStart(2, "0")).join("");
}

app.onError((err, c) => {
	const m = /(\d{3})\|(.*)/s.exec(err.message);
	if (m) return c.json({ error: m[2] }, Number(m[1]) as 400);
	console.error(err.message, err.stack);
	return c.json({ error: "internal error" }, 500);
});

async function body(req: Request, limit = 2_000_000): Promise<any> {
	const reader = req.body?.getReader() ?? fail(400, "body missing");
	const decoder = new TextDecoder();
	let text = "";
	for (let size = 0; ; ) {
		const { done, value } = await reader.read();
		if (done) break;
		size += value.length; // counted here: Content-Length can be absent or wrong
		if (size > limit) fail(413, "too large");
		text += decoder.decode(value, { stream: true });
	}
	try {
		const data = JSON.parse(text + decoder.decode());
		if (typeof data === "object" && data) return data;
	} catch {}
	return fail(400, "invalid JSON");
}

// --- public ---------------------------------------------------------------

// The pages themselves are static files in website/public.
let numbers: { at: number; stats: object } | undefined;
app.get("/stats.json", async (c) => {
	if (!numbers || c.env.DEV_LOGIN === "1" || Date.now() - numbers.at > 30_000) numbers = { at: Date.now(), stats: await hub(c.env).stats() };
	return c.json({ ...numbers.stats, sign_in: Boolean(c.env.GITHUB_CLIENT_ID) || c.env.DEV_LOGIN === "1" });
});

/** For monitoring: status 200 if all is well, else 503 with the reasons. Tells nothing that is private. */
app.get("/health", async (c) => {
	const { judge_seen, oldest_waiting } = await hub(c.env).health();
	const file = await c.env.RESULTS.get("public/info.json");
	const made = file ? ((await file.json()) as { made?: string }).made ?? null : null;
	const hours = (since: number) => (Date.now() - since) / 3_600_000;
	const problems: string[] = [];
	if (hours(judge_seen) > 1) problems.push("the judge has not been in touch for over an hour");
	if (oldest_waiting && hours(oldest_waiting) > 6) problems.push("work has been waiting to be checked for over 6 hours");
	// Made every night, right after the backup, so an old date means that the backup failed as well.
	// `made` is only a date and counts from midnight UTC, so 30 hours is 06:00 UTC on the next day.
	if (!made || hours(Date.parse(made)) > 30) problems.push("last night's backup and public download are missing");
	const time = (t: number | null) => (t ? new Date(t).toISOString() : null);
	return c.json({ ok: !problems.length, problems, judge_seen: time(judge_seen), oldest_waiting: time(oldest_waiting), backup: made },
		problems.length ? 503 : 200, { "Cache-Control": "no-store" });
});

const DOWNLOADS: Record<string, string> = {
	"cards.csv": "text/csv; charset=utf-8", "cards.jsonl.gz": "application/gzip", "info.json": "application/json",
};
app.get("/data/:name", async (c) => {
	const name = c.req.param("name");
	const o = Object.hasOwn(DOWNLOADS, name) ? await c.env.RESULTS.get(`public/${name}`) : null;
	if (!o) return c.notFound();
	const headers = new Headers({ "Content-Type": DOWNLOADS[name], "Cache-Control": "public, max-age=300", ETag: o.httpEtag, "Access-Control-Allow-Origin": "*", "X-Content-Type-Options": "nosniff" });
	if (name !== "info.json") headers.set("Content-Disposition", `attachment; filename="nsdap-${name}"`);
	return new Response(o.body, { headers });
});

const IMAGE = /^A3340-MF(KL|OK)-[A-Z0-9%]+-\d{5}(\.\d{1,15})?$/; // with a number at the end: a question about a correction
app.get("/card/:id", async (c) => {
	const id = c.req.param("id");
	const o = IMAGE.test(id) ? await c.env.RESULTS.get(`review/${id}.jpg`) : null;
	if (!o) return c.notFound();
	return new Response(o.body, { headers: { "Content-Type": "image/jpeg", "Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff" } });
});

// --- viewer ---------------------------------------------------------------

app.get("/search", async (c) => c.json(await search(c.env.SEARCH, c.req.query()), 200, { "Cache-Control": "public, max-age=300" }));
app.get("/leads", async (c) => c.json(await searchLeads(c.env, c.req.query()), 200, { "Cache-Control": "public, max-age=300" }));
app.get("/cards/:reel/:frame", async (c) => {
	const reel = c.req.param("reel").replace("`", "%60"), frame = Number(c.req.param("frame"));
	if (!REEL.test(reel) || !Number.isInteger(frame)) return c.notFound();
	const [cards, undecided] = await Promise.all([onImage(c.env.SEARCH, reel, frame), hub(c.env).undecided(reel, frame)]);
	return c.json({ cards, undecided, leads: cards.length ? [] : await leadsOn(c.env, reel, frame) }, 200, { "Cache-Control": "no-cache" });
});

/** Pieces of a reel's PDF, one after the other. The archive's bucket does not let other sites' pages read it, so they pass through here. */
const BLOCK = 65_536;
app.get("/scan/:reel/:blocks", async (c) => {
	const reel = c.req.param("reel"), list = c.req.param("blocks");
	// Hono decodes %60 to a backtick, and one real reel name has it.
	const name = reel.replace("`", "%60");
	if (!REEL.test(name) || !/^\d{1,5}(,\d{1,5}){0,31}$/.test(list)) return c.notFound();
	const base = c.env.SCANS_URL ?? "https://nara-nsdap.s3.us-east-2.amazonaws.com";
	let size = "";
	const parts = await Promise.all(list.split(",").map(async (n) => {
		const r = await fetch(`${base}/${name.replace(/-[^-]*$/, "")}/${name}/${name}.pdf`, { headers: { Range: `bytes=${+n * BLOCK}-${(+n + 1) * BLOCK - 1}` } });
		if (r.status !== 206) {
			await r.body?.cancel();
			fail(r.status === 404 || r.status === 416 ? 404 : 502, r.status === 404 ? "no such reel" : "the archive did not answer");
		}
		size = r.headers.get("Content-Range")?.split("/")[1] ?? "";
		return r.arrayBuffer();
	}));
	return new Response(new Blob(parts).stream(), { headers: { "Content-Type": "application/octet-stream", "Cache-Control": "public, max-age=31536000, immutable", "X-Size": size, "X-Content-Type-Options": "nosniff" } });
});
app.get("/join.txt", (c) => c.text(join(new URL(c.req.url).origin)));

// --- sign-in ----------------------------------------------------------------

/** With `web` the token goes into a cookie that scripts cannot read, else into the answer. */
async function issue(c: Context<{ Bindings: Env; Variables: { user: User } }>, handle: string, githubId: number | null, web: boolean) {
	const token = Array.from(crypto.getRandomValues(new Uint8Array(32)), (b) => b.toString(16).padStart(2, "0")).join("");
	await hub(c.env).signIn(handle, githubId, await sha256(token), web); // only the hash is stored
	if (!web) return c.json({ handle, token });
	setCookie(c, "kartei", token, { httpOnly: true, sameSite: "Strict", secure: c.req.url.startsWith("https:"), path: "/", maxAge: 90 * 86400 });
	return c.json({ handle });
}

const agreed = (b: any) => b.agree_cc0 === true || fail(400, "contributions are CC0; send agree_cc0: true to accept");

app.post("/auth/dev", async (c) => {
	if (c.env.DEV_LOGIN !== "1") return c.notFound();
	const b = await body(c.req.raw);
	agreed(b);
	if (!/^[a-z0-9-]{1,39}$/i.test(b.handle ?? "")) fail(400, "bad handle");
	return issue(c, b.handle, null, b.web === true);
});

const github = async (env: Env, path: string, params: Record<string, string>): Promise<any> => {
	const r = await fetch((env.GITHUB_URL ?? "https://github.com") + path, {
		method: "POST",
		headers: { Accept: "application/json", "Content-Type": "application/json", "User-Agent": "open-nzs" },
		body: JSON.stringify({ client_id: env.GITHUB_CLIENT_ID ?? fail(503, "GitHub sign-in is not set up"), ...params }),
	});
	const answer: any = await r.json().catch(() => null); // refusals come as JSON too, with or without an error status
	return r.ok || answer?.error ? answer : fail(502, "GitHub did not answer");
};

app.post("/auth/start", async (c) => {
	agreed(await body(c.req.raw));
	const d = await github(c.env, "/login/device/code", {});
	if (!d?.device_code) fail(502, `GitHub refused the sign-in: ${d?.error ?? "no reason given"}`);
	return c.json({ device_code: d.device_code, user_code: d.user_code, url: d.verification_uri, interval: d.interval });
});

app.post("/auth/finish", async (c) => {
	const b = await body(c.req.raw);
	agreed(b);
	const t = await github(c.env, "/login/oauth/access_token", {
		device_code: String(b.device_code), grant_type: "urn:ietf:params:oauth:grant-type:device_code",
	});
	if (!t) fail(502, "GitHub did not answer");
	if (t.error) return c.json({ waiting: t.error }, 202);
	const r = await fetch(`${c.env.GITHUB_API_URL ?? "https://api.github.com"}/user`, {
		headers: { Authorization: `Bearer ${t.access_token}`, "User-Agent": "open-nzs" },
	});
	const u = r.ok ? ((await r.json()) as { login: string; id: number }) : fail(502, "GitHub did not answer");
	return issue(c, u.login, u.id, b.web === true); // GitHub's token is dropped here
});

// --- volunteers -------------------------------------------------------------

async function whoIs(c: Context<{ Bindings: Env; Variables: { user: User } }>): Promise<User | null> {
	const header = c.req.header("Authorization")?.replace(/^Bearer /, "");
	const cookie = getCookie(c, "kartei");
	// A cookie is sent along by itself, so changes must come from our own pages.
	if (!header && cookie && c.req.method !== "GET" && c.req.header("Origin") !== new URL(c.req.url).origin) fail(403, "wrong origin");
	const token = header ?? cookie;
	return token ? hub(c.env).userByToken(await sha256(token)) : null;
}

// Anyone may look at a card. Saving an answer needs an account.
app.get("/review/next", async (c) => {
	const user = await whoIs(c);
	return c.json({ handle: user?.handle ?? null, image: await hub(c.env).reviewNext(user) }, 200, { "Cache-Control": "no-store" });
});

app.use("/api/*", async (c, next) => {
	c.set("user", (await whoIs(c)) ?? fail(401, "please sign in"));
	await next();
});

app.post("/api/review/:id", async (c) => {
	const b = await body(c.req.raw, 10_000);
	const id = c.req.param("id");
	if (b.pass === true) {
		await hub(c.env).reviewPass(c.get("user"), id);
		return c.json({ passed: true });
	}
	const ok = Number.isInteger(b.card) && typeof b.value === "string" && b.value.length <= 200 && (b.field === "" || FIELDS.has(b.field));
	if (!ok) fail(400, "bad answer");
	return c.json({ left: await hub(c.env).reviewAnswer(c.get("user"), id, b.card, b.field, b.value.trim()) });
});

/** A correction from the viewer. Only for cards that are published, so never for hidden test cards. */
app.post("/api/correct", async (c) => {
	const b = await body(c.req.raw, 10_000);
	const reel = String(b.reel ?? "");
	const ok = REEL.test(reel) && Number.isInteger(b.frame) && Number.isInteger(b.card) && FIELDS.has(b.field) && typeof b.value === "string" && b.value.length <= 200;
	if (!ok) fail(400, "bad correction");
	const card = (await onImage(c.env.SEARCH, reel, b.frame)).find((k) => k.card === b.card) ?? fail(404, "this card is not published");
	const value = b.value.trim(), [now, status] = card.fields[b.field] ?? ["", "empty"];
	if (value === (status === "unreadable" ? "[unclear]" : status === "empty" ? "" : now)) fail(400, "same");
	await hub(c.env).suggest(c.get("user"), reel, b.frame, b.card, b.field, value);
	return c.json({ kept: true });
});

app.post("/api/signout", async (c) => {
	await hub(c.env).signOut(c.get("user"));
	return c.json({ signed_out: true });
});

app.get("/api/me", async (c) => c.json(await hub(c.env).mine(c.get("user"))));

app.post("/api/lease", async (c) => {
	const b = await body(c.req.raw);
	const kind: Kind = b.kind === "prep" || b.kind === "read" ? b.kind : fail(400, "kind must be prep or read");
	const model = kind === "read" ? String(b.model ?? "").slice(0, 100) : "";
	const got = await hub(c.env).lease(c.get("user"), kind, model, b.batch === true, Math.trunc(Number(b.groups)) || 0);
	return got ? c.json(got) : c.json({ message: "no work of this kind right now" }, 404);
});

app.post("/api/lease/:id/heartbeat", async (c) =>
	c.json({ expires_at: await hub(c.env).heartbeat(c.get("user"), c.req.param("id")) }));

app.post("/api/lease/:id/release", async (c) => {
	await hub(c.env).release(c.get("user"), c.req.param("id"));
	return c.json({ released: true });
});

app.post("/api/lease/:id/submit", async (c) => {
	const user = c.get("user");
	const leaseId = c.req.param("id");
	const want = await hub(c.env).expected(user, leaseId);
	const data = clean(want.kind, want.items, await body(c.req.raw));
	const key = `submissions/${leaseId}.json`;
	await c.env.RESULTS.put(key, JSON.stringify(data));
	await hub(c.env).submit(user, leaseId, key);
	return c.json({ submitted: true });
});

// --- judge ------------------------------------------------------------------

app.use("/admin/*", async (c, next) => {
	const given = await sha256(c.req.header("Authorization") ?? "");
	const want = await sha256(`Bearer ${c.env.ADMIN_TOKEN}`);
	if (!c.env.ADMIN_TOKEN || given !== want) fail(401, "not allowed");
	await next();
});

app.post("/admin/reels", async (c) => {
	const b = await body(c.req.raw);
	const ok = Array.isArray(b.reels) && b.reels.every((r: unknown) => typeof r === "string" && /^A3340-MF(KL|OK)-[A-Z0-9%]+$/.test(r));
	if (!ok) fail(400, "bad reel list");
	return c.json({ added: await hub(c.env).addReels(b.reels, Number(b.priority) || 0) });
});

/** Read the owner's cards once more, after the instructions for reading have grown. */
app.post("/admin/again", async (c) => {
	const b = await body(c.req.raw);
	if (typeof b.family !== "string" || !Number.isInteger(b.before) || !Number.isInteger(b.limit) || b.limit < 1) fail(400, "family, before and limit are needed");
	return c.json({ groups: await hub(c.env).again(b.family, b.before, b.limit) });
});

app.post("/admin/gold", async (c) => {
	const b = await body(c.req.raw);
	const ok = Array.isArray(b.groups) && b.groups.every((g: any) => g?.id && g.reel && typeof g.hand === "boolean" && Array.isArray(g.frames)
		&& g.frames.every((f: FrameRef) => Number.isInteger(f.frame) && isCrop(f.crop)));
	if (!ok) fail(400, "bad groups");
	await hub(c.env).setGold(b.groups);
	return c.json({ groups: b.groups.length });
});

app.get("/admin/waiting", async (c) => c.json(await hub(c.env).waitingReels()));

app.get("/admin/review", async (c) => c.json(await hub(c.env).reviewAnswers()));

/** One image with its questions. */
app.post("/admin/review/:id", async (c) => {
	const b = await body(c.req.raw);
	const id = c.req.param("id");
	const ok = IMAGE.test(id) && typeof b.image === "string" && Array.isArray(b.cards) && b.cards.length > 0 && b.cards.length <= 4
		&& b.cards.every((k: any) => k && typeof k.fields === "object" && k.fields && Object.keys(k.fields).every((f) => CORE.has(f)));
	if (!ok) fail(400, "bad question");
	await c.env.RESULTS.put(`review/${id}.jpg`, Uint8Array.from(atob(b.image), (x) => x.charCodeAt(0)));
	await hub(c.env).reviewAdd(id, id.slice(0, -6), b.cards);
	return c.json({ ok: true });
});

app.post("/admin/review/:id/need", async (c) => {
	const b = await body(c.req.raw);
	if (!Number.isInteger(b.need) || b.need < 1 || b.need > 20) fail(400, "bad number");
	await hub(c.env).reviewNeed(c.req.param("id"), b.need);
	return c.json({ ok: true });
});

app.post("/admin/review/:id/close", async (c) => {
	const b = await body(c.req.raw);
	if (!Array.isArray(b.credits) || !b.credits.every((u: unknown) => typeof u === "string")) fail(400, "credits must list people");
	await hub(c.env).reviewClose(c.req.param("id"), b.credits);
	return c.json({ ok: true });
});

app.get("/admin/suggestions", async (c) => c.json(await hub(c.env).suggested()));

/** Make a question of a suggestion, or put it aside if the card has changed too much. */
app.post("/admin/suggestions", async (c) => {
	const b = await body(c.req.raw);
	const aside = b.cards === null;
	const ok = IMAGE.test(b.id ?? "") && b.id.includes(".") && REEL.test(b.reel ?? "") && Number.isInteger(b.frame) && Number.isInteger(b.card) && FIELDS.has(b.field)
		&& (aside || (typeof b.image === "string" && Array.isArray(b.cards) && b.cards.length <= 4 && b.cards[b.card - 1]?.fields?.[b.field]?.open === true));
	if (!ok) fail(400, "bad question");
	if (!aside) await c.env.RESULTS.put(`review/${b.id}.jpg`, Uint8Array.from(atob(b.image), (x) => x.charCodeAt(0)));
	await hub(c.env).suggestionAsked(b.id, b.reel, b.frame, b.card, b.field, b.cards);
	return c.json({ ok: true });
});

app.get("/admin/tables", (c) => c.json(BACKUP));
app.get("/admin/table/:name", async (c) => c.json(await hub(c.env).dump(c.req.param("name"), Math.max(0, Math.trunc(Number(c.req.query("offset"))) || 0))));

/** Stored files, a page at a time. They are never overwritten, so a backup only needs the new ones. */
app.get("/admin/files", async (c) => {
	const l = await c.env.RESULTS.list({ cursor: c.req.query("cursor") || undefined, prefix: c.req.query("prefix") || undefined });
	return c.json({ files: l.objects.map((o) => [o.key, o.size]), cursor: l.truncated ? l.cursor : null });
});
app.get("/admin/file", async (c) => new Response(((await c.env.RESULTS.get(c.req.query("key") ?? "")) ?? fail(404, "no such file")).body));

app.post("/admin/restore", async (c) => {
	const b = await body(c.req.raw, 25_000_000);
	if (!["begin", "rows", "end"].includes(b.step)) fail(400, "bad step");
	return c.json({ rows: await hub(c.env).restore(b.step, b.table, b.rows) });
});

/** The same results for the viewer's search, a stretch of one reel at a time. */
app.post("/admin/search/:reel", async (c) => {
	const reel = c.req.param("reel").replace("`", "%60");
	const b = await body(c.req.raw);
	const ok = REEL.test(reel) && [b.from, b.to].every(Number.isInteger) && Array.isArray(b.cards) && b.cards.length <= 500
		&& b.cards.every((k: any) => Number.isInteger(k?.frame) && k.frame >= b.from && k.frame <= b.to && Number.isInteger(k.card) && typeof k.fields === "object" && k.fields && isFiles(k.files));
	if (!ok) fail(400, "bad cards");
	await load(c.env.SEARCH, reel, b.from, b.to, b.cards);
	return c.json({ cards: b.cards.length });
});

/** Results for everyone, made on the judge's machine. */
app.post("/admin/publish/:name", async (c) => {
	const name = c.req.param("name");
	if (!Object.hasOwn(DOWNLOADS, name)) fail(400, "unknown file");
	await c.env.RESULTS.put(`public/${name}`, c.req.raw.body ?? fail(400, "body missing"));
	return c.json({ ok: true });
});

app.post("/admin/restore-file", async (c) => {
	const b = await body(c.req.raw, 25_000_000);
	const ok = /^((submissions|compared)\/[\w-]+\.json|review\/[\w%.-]+\.jpg)$/.test(b.key ?? "") && typeof b.data === "string";
	if (!ok) fail(400, "bad file");
	const saved = await c.env.RESULTS.put(b.key, Uint8Array.from(atob(b.data), (x) => x.charCodeAt(0)), { onlyIf: new Headers({ "If-None-Match": "*" }) }); // never overwrites
	return c.json({ saved: Boolean(saved) });
});

app.get("/admin/pending", async (c) => c.json(await hub(c.env).pending()));
app.get("/admin/ready", async (c) => c.json(await hub(c.env).ready()));

app.get("/admin/names/:reel", async (c) => c.json(await hub(c.env).names(c.req.param("reel"))));

app.get("/admin/finished", async (c) => c.json(await hub(c.env).finished()));

app.get("/admin/people/:reel", async (c) => c.json(await hub(c.env).people(c.req.param("reel"))));

app.post("/admin/finish/:reel", async (c) => {
	const b = await body(c.req.raw);
	if (!Array.isArray(b.reopen) || !b.reopen.every(Number.isInteger)) fail(400, "reopen must list frames");
	return c.json({ reopened: await hub(c.env).finish(c.req.param("reel"), b.reopen) });
});

app.get("/admin/submission/:id", async (c) => {
	const s = await hub(c.env).submission(c.req.param("id"));
	const o = (await c.env.RESULTS.get(s.key)) ?? fail(404, "file missing");
	return c.json({ work: s.work, data: await o.json() });
});

app.post("/admin/verdict/:id", async (c) => {
	const b = await body(c.req.raw);
	if (typeof b.accept !== "boolean") fail(400, "accept missing");
	const leaseId = c.req.param("id");
	const s = await hub(c.env).submission(leaseId);
	let prep: { reel: string; typed: FrameRef[]; hand: FrameRef[] } | null = null;
	if (s.kind === "prep" && b.accept) {
		const o = (await c.env.RESULTS.get(s.key)) ?? fail(404, "file missing");
		const d = (await o.json()) as { reel: string; frames: [string, number[], number?][] };
		prep = { reel: d.reel, typed: [], hand: [] };
		for (const [i, [kind, crop, hand]] of d.frames.entries()) {
			if (kind === "front") prep[(hand ?? 1) >= script.hand_from ? "hand" : "typed"].push({ frame: i + 1, crop });
		}
	}
	await hub(c.env).verdict(leaseId, b, prep);
	return c.json({ ok: true });
});

/** A list of [frame, text], such as surnames. */
function pairs(x: unknown): [number, string][] {
	const list = x ?? [];
	return Array.isArray(list) && list.every((n: unknown) => Array.isArray(n) && n.length === 2 && Number.isInteger(n[0])
		&& typeof n[1] === "string" && n[1].length <= 200) ? list as [number, string][] : fail(400, "expected a list of [frame, text]");
}

app.post("/admin/closed/:reel", async (c) => {
	const b = await body(c.req.raw);
	if (!Array.isArray(b.frames) || !b.frames.every(Number.isInteger)) fail(400, "frames must list frames");
	return c.json(await hub(c.env).closed(c.req.param("reel"), b.frames));
});

app.post("/admin/correct/:id", async (c) => {
	const b = await body(c.req.raw);
	const task = c.req.param("id");
	if (!/^[0-9a-z]{15}$/.test(task)) fail(400, "bad id");
	const checked = pairs(b.checked);
	const round = await hub(c.env).round(task);
	const corrected = await hub(c.env).correct(task, checked, pairs(b.names));
	// Files are never overwritten: the newest one that has a frame counts.
	await c.env.RESULTS.put(`compared/${task}-${round}-person-${Date.now()}.json`, JSON.stringify(b.result));
	return c.json({ corrected: corrected.length });
});

app.post("/admin/settle/:id", async (c) => {
	const b = await body(c.req.raw);
	const task = c.req.param("id");
	if (!/^[0-9a-z]{15}$/.test(task)) fail(400, "bad id");
	if (!Array.isArray(b.open) || !b.open.every(Number.isInteger)) fail(400, "open must list frames");
	const [names, checked] = [pairs(b.names), pairs(b.checked)];
	// One file per round: later rounds hold only the frames that were still open.
	// A person or the order on film may finish a group bit by bit, so each time gets its own file.
	const suffix = checked.length ? `-person-${Date.now()}` : b.final ? `-final-${Date.now()}` : "";
	await c.env.RESULTS.put(`compared/${task}-${await hub(c.env).round(task)}${suffix}.json`, JSON.stringify(b.result));
	return c.json({ status: await hub(c.env).settle(task, b.open, names, checked) });
});

app.post("/admin/block/:user", async (c) => {
	await hub(c.env).block(c.req.param("user"));
	return c.json({ blocked: true });
});

export default app;
