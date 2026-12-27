import script from "../../client/src/kartei/script.json";
import { Hono } from "hono";
import type { Env, FrameRef, Kind, User } from "./hub";
import { fail } from "./hub";
import { join, page } from "./pages";
import { clean, isCrop } from "./validate";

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

app.get("/", async (c) => c.html(page(await hub(c.env).stats())));
app.get("/stats.json", async (c) => c.json(await hub(c.env).stats()));
app.get("/join.txt", (c) => c.text(join(new URL(c.req.url).origin)));

// --- sign-in ----------------------------------------------------------------

async function issue(env: Env, handle: string, githubId: number | null) {
	const token = Array.from(crypto.getRandomValues(new Uint8Array(32)), (b) => b.toString(16).padStart(2, "0")).join("");
	await hub(env).signIn(handle, githubId, await sha256(token)); // only the hash is stored
	return { handle, token };
}

const agreed = (b: any) => b.agree_cc0 === true || fail(400, "contributions are CC0; send agree_cc0: true to accept");

app.post("/auth/dev", async (c) => {
	if (c.env.DEV_LOGIN !== "1") return c.notFound();
	const b = await body(c.req.raw);
	agreed(b);
	if (!/^[a-z0-9-]{1,39}$/i.test(b.handle ?? "")) fail(400, "bad handle");
	return c.json(await issue(c.env, b.handle, null));
});

const github = async (env: Env, path: string, params: Record<string, string>): Promise<any> => {
	const r = await fetch((env.GITHUB_URL ?? "https://github.com") + path, {
		method: "POST",
		headers: { Accept: "application/json", "Content-Type": "application/json", "User-Agent": "open-nzs" },
		body: JSON.stringify({ client_id: env.GITHUB_CLIENT_ID ?? fail(503, "GitHub sign-in is not set up"), ...params }),
	});
	return r.ok ? r.json() : fail(502, "GitHub did not answer");
};

app.post("/auth/start", async (c) => {
	agreed(await body(c.req.raw));
	const d = await github(c.env, "/login/device/code", {});
	return c.json({ device_code: d.device_code, user_code: d.user_code, url: d.verification_uri, interval: d.interval });
});

app.post("/auth/finish", async (c) => {
	const b = await body(c.req.raw);
	agreed(b);
	const t = await github(c.env, "/login/oauth/access_token", {
		device_code: String(b.device_code), grant_type: "urn:ietf:params:oauth:grant-type:device_code",
	});
	if (t.error) return c.json({ waiting: t.error }, 202);
	const r = await fetch(`${c.env.GITHUB_API_URL ?? "https://api.github.com"}/user`, {
		headers: { Authorization: `Bearer ${t.access_token}`, "User-Agent": "open-nzs" },
	});
	const u = r.ok ? ((await r.json()) as { login: string; id: number }) : fail(502, "GitHub did not answer");
	return c.json(await issue(c.env, u.login, u.id)); // GitHub's token is dropped here
});

// --- volunteers -------------------------------------------------------------

app.use("/api/*", async (c, next) => {
	const token = c.req.header("Authorization")?.replace(/^Bearer /, "") ?? "";
	const user = token ? await hub(c.env).userByToken(await sha256(token)) : null;
	c.set("user", user ?? fail(401, "please sign in"));
	await next();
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

app.post("/admin/gold", async (c) => {
	const b = await body(c.req.raw);
	const ok = Array.isArray(b.groups) && b.groups.every((g: any) => g?.id && g.reel && typeof g.hand === "boolean" && Array.isArray(g.frames)
		&& g.frames.every((f: FrameRef) => Number.isInteger(f.frame) && isCrop(f.crop)));
	if (!ok) fail(400, "bad groups");
	await hub(c.env).setGold(b.groups);
	return c.json({ groups: b.groups.length });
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
