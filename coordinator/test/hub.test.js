// Runs the real Worker in workerd through `wrangler dev`, with a throwaway state folder.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test } from "node:test";

const PORT = 20000 + Math.floor(Math.random() * 20000);
const URL_ = `http://127.0.0.1:${PORT}`;
const state = mkdtempSync(join(tmpdir(), "open-nzs-test-"));
let dev, github, log = "";

const call = async (path, { token, body, method } = {}) => {
	const r = await fetch(URL_ + path, {
		method: method ?? (body ? "POST" : "GET"),
		headers: { "Content-Type": "application/json", ...(token && { Authorization: `Bearer ${token}` }) },
		body: body && JSON.stringify(body),
	});
	const text = await r.text();
	let json;
	try { json = JSON.parse(text); } catch {}
	return { status: r.status, json, text };
};
const admin = (path, body) => call(`/admin/${path}`, { token: "test-admin", body });
const user = async (handle) => (await call("/auth/dev", { body: { handle, agree_cc0: true } })).json.token;
const lease = (token, body) => call("/api/lease", { token, body });

const CROP = [0.1, 0.1, 0.9, 0.9];
const prepBody = (kinds) => ({ pages: kinds.length, bytes: 1, sha256: "a".repeat(64), frames: kinds.map((k) => k === "front" ? [k, CROP, 0.02] : k === "hand" ? ["front", CROP, 0.98] : [k, CROP]) });
const readBody = (items, cards = [{ nachname: "Zwarg", evil: "x" }]) => ({
	results: Object.fromEntries(items.map((i) => [i.id, Object.fromEntries(i.frames.map((f) => [f.frame, { cards }]))])),
});
/** Add a reel and turn it into read groups. */
async function prepare(reel, fronts, who) {
	await admin("reels", { reels: [reel], priority: -9 });
	const l = (await lease(who, { kind: "prep" })).json;
	assert.equal(l.items[0].reel, reel);
	await call(`/api/lease/${l.lease}/submit`, { token: who, body: prepBody(["blank", ...Array(fronts).fill("front")]) });
	assert.equal((await admin(`verdict/${l.lease}`, { accept: true })).status, 200);
}

before(async () => {
	github = createServer((req, res) => {
		const reply = { "/login/device/code": { device_code: "d", user_code: "AB-12", verification_uri: "https://github.com/login/device", interval: 1 },
			"/login/oauth/access_token": { access_token: "gh-secret" }, "/user": { login: "octo", id: 7 } }[req.url];
		if (req.url === "/user") assert.equal(req.headers.authorization, "Bearer gh-secret");
		res.setHeader("Content-Type", "application/json");
		res.end(JSON.stringify(reply));
	}).listen(0, "127.0.0.1");
	await new Promise((r) => github.once("listening", r));
	const gh = `http://127.0.0.1:${github.address().port}`;
	const vars = { ADMIN_TOKEN: "test-admin", DEV_LOGIN: "1", LEASE_SECONDS: "3", GITHUB_CLIENT_ID: "x", GITHUB_URL: gh, GITHUB_API_URL: gh };
	dev = spawn("npx", ["wrangler", "dev", "--port", PORT, "--inspector-port", PORT + 1, "--persist-to", state, "--show-interactive-dev-session=false",
		...Object.entries(vars).flatMap(([k, v]) => ["--var", `${k}:${v}`])], { detached: true, env: { ...process.env, WRANGLER_SEND_METRICS: "false" } });
	dev.stdout.on("data", (d) => (log += d));
	dev.stderr.on("data", (d) => (log += d));
	for (let i = 0; i < 150; i++) {
		try { if ((await fetch(`${URL_}/stats.json`)).ok) return; } catch {}
		await new Promise((r) => setTimeout(r, 200));
	}
	throw new Error(`wrangler did not start:\n${log}`);
});
after(() => {
	try { process.kill(-dev.pid, "SIGTERM"); } catch {}
	github.close();
	rmSync(state, { recursive: true, force: true });
});

test("access rules", async () => {
	assert.equal((await call("/api/me")).status, 401);
	assert.equal((await call("/admin/pending")).status, 401);
	assert.equal((await call("/admin/pending", { token: "undefined" })).status, 401);
	assert.equal((await call("/auth/dev", { body: { handle: "x" } })).status, 400); // no CC0 agreement
	const t = await user("access");
	assert.equal((await call("/admin/pending", { token: t })).status, 401);
	assert.equal((await lease(t, { kind: "dance" })).status, 400);
	assert.equal((await user("access")) === t, false);
	assert.equal((await call("/api/me", { token: t })).status, 401); // replaced by the newer sign-in
});

test("GitHub sign-in", async () => {
	const s = (await call("/auth/start", { body: { agree_cc0: true } })).json;
	assert.equal(s.user_code, "AB-12");
	const r = (await call("/auth/finish", { body: { agree_cc0: true, device_code: s.device_code } })).json;
	assert.equal(r.handle, "octo");
	assert.equal((await call("/api/me", { token: r.token })).json.handle, "octo");
	assert.equal(JSON.stringify(r).includes("gh-secret"), false);
	assert.equal((await call("/auth/dev", { body: { handle: "octo", agree_cc0: true } })).status, 409); // no takeover
});

test("simultaneous requests never share prep work", async () => {
	const people = await Promise.all(Array.from({ length: 12 }, (_, i) => user(`racer${i}`)));
	await admin("reels", { reels: Array.from({ length: 6 }, (_, i) => `A3340-MFKL-R000${i}`) });
	const got = await Promise.all(people.map((t) => lease(t, { kind: "prep" })));
	const reels = got.filter((g) => g.status === 200).map((g) => g.json.items[0].reel);
	assert.equal(reels.length, 6);
	assert.equal(new Set(reels).size, 6);
	assert.equal(got.filter((g) => g.status === 404).length, 6);
	// Nobody submits: after the lease runs out the reels are free again.
	await new Promise((r) => setTimeout(r, 3300));
	const holder = got.findIndex((g) => g.status === 200);
	const late = await call(`/api/lease/${got[holder].json.lease}/submit`, { token: people[holder], body: prepBody(["blank"]) });
	assert.equal(late.status, 409);
	const again = await lease(people[holder], { kind: "prep" });
	assert.equal(again.status, 200);
	await call(`/api/lease/${again.json.lease}/release`, { token: people[holder], method: "POST" });
});

test("reading: independence, hidden tests, agreement", async () => {
	const [a, b, c, d] = await Promise.all(["anna", "ben", "cem", "dora"].map(user));
	await prepare("A3340-MFOK-T0001", 10, a); // 10 fronts -> groups of 4, 4, 2
	await admin("gold", { groups: [{ id: "g1", reel: "A3340-MFKL-X0001", hand: false, frames: [1, 2, 3, 4].map((frame) => ({ frame, crop: CROP })) }] });

	assert.equal((await lease(a, { kind: "read", model: "mystery" })).status, 400);
	const la = (await lease(a, { kind: "read", model: "qwen-1" })).json;
	assert.equal(la.items.length, 4); // 3 groups and 1 test
	for (const i of la.items) assert.deepEqual(Object.keys(i).sort(), ["frames", "id", "reel"]); // nothing marks the test

	assert.equal((await lease(b, { kind: "read", model: "Qwen4" })).status, 404); // other person, same family
	const lb = (await lease(b, { kind: "read", model: "gemma-4" })).json;
	assert.equal(lb.items.length, 4);
	assert.equal((await lease(c, { kind: "read", model: "mistral" })).status, 404); // both places taken

	const partial = readBody(la.items);
	delete partial.results[la.items[0].id];
	assert.equal((await call(`/api/lease/${la.lease}/submit`, { token: a, body: partial })).status, 400);
	assert.equal((await call(`/api/lease/${la.lease}/submit`, { token: b, body: readBody(la.items) })).status, 404); // not theirs
	assert.equal((await call(`/api/lease/${la.lease}/submit`, { token: a, body: readBody(la.items) })).status, 200);
	assert.equal((await call(`/api/lease/${la.lease}/submit`, { token: a, body: readBody(la.items) })).status, 409); // no replay
	assert.equal((await lease(a, { kind: "read", model: "gemma" })).status, 404); // same person, other model
	await call(`/api/lease/${lb.lease}/submit`, { token: b, body: readBody(lb.items) });

	const stored = (await admin(`submission/${la.lease}`)).json;
	assert.equal(stored.work.filter((w) => w.task === null).length, 1);
	assert.equal(JSON.stringify(stored.data).includes("evil"), false);
	assert.equal((await admin("ready")).json.length, 0); // nothing counts before the verdict
	for (const l of [la, lb]) assert.equal((await admin(`verdict/${l.lease}`, { accept: true, gold_right: 3, gold_total: 4 })).status, 200);

	const ready = (await admin("ready")).json;
	assert.equal(ready.length, 3);
	assert.equal(ready[0].leases.length, 2);
	assert.equal((await admin(`settle/${ready[0].id}`, { open: [], result: {} })).json.status, "done");
	const [doubtful, ...fine] = ready[1].frames;
	assert.equal((await admin(`settle/${ready[1].id}`, { open: [doubtful.frame], result: {} })).json.status, "open");
	assert.equal((await call("/stats.json")).json.frames_agreed, ready[0].frames.length + fine.length);

	// The disputed group goes to a third person with a third kind of model.
	const lc = (await lease(c, { kind: "read", model: "mistral" })).json;
	assert.equal(lc.items.filter((i) => i.reel === "A3340-MFOK-T0001").length, 1);
	assert.deepEqual(lc.items.map((i) => i.frames.length), [1, 1]); // only the doubtful frame, and a test of equal size
	await call(`/api/lease/${lc.lease}/submit`, { token: c, body: readBody(lc.items) });
	await admin(`verdict/${lc.lease}`, { accept: false, reason: "test" });
	assert.equal((await lease(d, { kind: "read", model: "glm" })).json.items.length, 2); // rejected work is offered again

	// Blocking someone reopens what is not settled, and removes them from the board.
	const id = (await admin("pending")).json; // none waiting
	assert.equal(id.length, 0);
	const ben = ready[2].leases.find((x) => x.family === "google").user;
	await admin(`block/${ben}`, {});
	assert.equal((await lease(b, { kind: "read", model: "gemma" })).status, 403);
	assert.equal((await admin("ready")).json.length, 0);
	const names = (await call("/stats.json")).json.board.map((x) => x.handle);
	assert.ok(names.includes("anna") && !names.includes("ben") && !names.includes("cem"));
});

test("new accounts get one piece of work at a time", async () => {
	const t = await user("newbie");
	await prepare("A3340-MFOK-T0002", 60, await user("helper"));
	await prepare("A3340-MFOK-T0003", 1, t); // checked reel work does not make someone a known reader
	assert.equal((await lease(t, { kind: "read", model: "qwen" })).status, 200);
	assert.equal((await lease(t, { kind: "read", model: "qwen" })).status, 429);
});

test("handwriting goes to strong models first", async () => {
	const [e, f, g, h] = await Promise.all(["emil", "frida", "gerd", "hanna"].map(user));
	const reel = "A3340-MFKL-T0009";
	await admin("reels", { reels: [reel], priority: -9 });
	const p = (await lease(e, { kind: "prep" })).json;
	const sent = await call(`/api/lease/${p.lease}/submit`, { token: e, body: prepBody([...Array(4).fill("hand"), "front"]) });
	assert.equal(sent.status, 200);
	await admin(`verdict/${p.lease}`, { accept: true });
	const mine = (l) => l.json.items.filter((i) => i.reel === reel).map((i) => i.frames.length);

	const weak = await lease(f, { kind: "read", model: "qwen", groups: 12 });
	assert.ok(!mine(weak).includes(4)); // the handwritten group is not offered
	const strong = await lease(g, { kind: "read", model: "claude-sonnet-5-6", groups: 12 });
	assert.ok(mine(strong).includes(4));
	const second = await lease(h, { kind: "read", model: "kimi-k3", groups: 12 });
	assert.ok(mine(second).includes(4));
	for (const [l, who] of [[weak, f], [strong, g], [second, h]]) { // a small reel is judged once nothing is outstanding
		await call(`/api/lease/${l.json.lease}/submit`, { token: who, body: readBody(l.json.items) });
		await admin(`verdict/${l.json.lease}`, { accept: true });
	}
	const [t] = (await admin("ready")).json.filter((x) => x.reel === reel && x.frames.length === 4);
	await admin(`settle/${t.id}`, { open: [t.frames[0].frame], result: {} });
	const third = await lease(await user("ida"), { kind: "read", model: "glm", groups: 12 }); // now any model may help
	assert.ok(mine(third).includes(1));
});

test("groups wait for their neighbours on film", async () => {
	const [x, y] = await Promise.all(["xaver", "yvonne"].map(user));
	const reel = "A3340-MFOK-T0011";
	await prepare(reel, 40, x);
	const here = async () => (await admin("ready")).json.filter((t) => t.reel === reel);
	const work = [];
	for (const [who, model] of [[x, "qwen"], [y, "gemma"]]) { // new accounts start with few groups
		const l = (await lease(who, { kind: "read", model, groups: 2 })).json;
		await call(`/api/lease/${l.lease}/submit`, { token: who, body: readBody(l.items) });
		await admin(`verdict/${l.lease}`, { accept: true });
		work.push(l);
	}
	assert.deepEqual(await here(), []); // at most two groups are read, the rest of the reel is outstanding
	for (const [who, model] of [[x, "qwen"], [y, "gemma"]]) {
		const l = (await lease(who, { kind: "read", model, groups: 12 })).json;
		await call(`/api/lease/${l.lease}/submit`, { token: who, body: readBody(l.items) });
		await admin(`verdict/${l.lease}`, { accept: true });
	}
	const ready = await here();
	assert.ok(ready.length >= 5);
	const [t] = ready, [first, second] = t.frames.map((f) => f.frame);
	assert.equal((await admin(`settle/${t.id}`, { open: [second], names: [[first, 5]], result: {} })).status, 400);
	await admin(`settle/${t.id}`, { open: [second], names: [[first, "Zwarg"], [second, "Zwang"], [999, "Fremd"]], result: {} });
	assert.deepEqual((await admin(`names/${reel}`)).json, [[first, "Zwarg"]]); // only closed frames of this group
});

test("final check of a finished reel", async () => {
	const [m, n, o] = await Promise.all(["mona", "nils", "olga"].map(user));
	const reel = "A3340-MFOK-T0012";
	await prepare(reel, 4, m);
	const read = async (who, model) => {
		const l = (await lease(who, { kind: "read", model, groups: 12 })).json;
		await call(`/api/lease/${l.lease}/submit`, { token: who, body: readBody(l.items) });
		await admin(`verdict/${l.lease}`, { accept: true });
		return l.items.filter((i) => i.reel === reel).flatMap((i) => i.frames.map((f) => f.frame));
	};
	const mine = async (what) => (await admin(what)).json.filter((t) => t.reel === reel);
	await read(m, "qwen");
	await read(n, "gemma");
	const [t] = await mine("ready");
	assert.equal(t.final, 0);
	assert.equal((await mine("finished")).length, 0); // not settled yet
	const all = t.frames.map((f) => f.frame);
	await admin(`settle/${t.id}`, { open: [], names: all.map((f) => [f, "Zwarg"]), result: {} });
	assert.deepEqual((await mine("finished"))[0].groups, []);
	const before = (await call("/stats.json")).json.frames_agreed;
	assert.equal((await admin(`finish/${reel}`, { reopen: ["x"] })).status, 400);
	assert.equal((await admin(`finish/${reel}`, { reopen: [all[1], 999] })).json.reopened, 1);
	assert.equal((await admin(`finish/${reel}`, { reopen: [all[2]] })).json.reopened, 0); // only once per reel
	assert.equal((await mine("finished")).length, 0);
	assert.equal((await call("/stats.json")).json.frames_agreed, before - 1);
	assert.equal((await admin(`names/${reel}`)).json.length, 3);

	assert.deepEqual(await read(o, "glm"), [all[1]]); // someone else, only that frame
	const [again] = await mine("ready");
	assert.deepEqual([again.final, again.frames.map((f) => f.frame), again.leases.length], [1, [all[1]], 3]);
	assert.equal((await admin(`settle/${again.id}`, { open: [all[1]], result: {} })).json.status, "open");
	const people = async () => (await admin(`people/${reel}`)).json;
	assert.deepEqual(await people(), []); // a fourth model comes first
	assert.deepEqual(await read(await user("pia"), "claude"), [all[1]]);
	assert.equal((await admin(`settle/${again.id}`, { open: [all[1]], result: {} })).json.status, "human");
	const [group] = await people();
	assert.deepEqual([group.id, group.frames.map((f) => f.frame), group.leases.length], [again.id, [all[1]], 4]);
	assert.equal((await admin(`settle/${again.id}`, { open: [], names: [[all[1], "Zweck"]], checked: [[all[1], "v1"]], result: {} })).json.status, "done");
	assert.deepEqual(await people(), []);

	const closed = async (...frames) => (await admin(`closed/${reel}`, { frames })).json.flatMap((g) => g.frames.map((f) => [f.frame, f.version]));
	assert.deepEqual((await closed(...all)).sort(), all.map((f) => [f, f === all[1] ? "v1" : null]).sort());
	const agreed = (await call("/stats.json")).json.frames_agreed;
	assert.equal((await admin(`correct/${again.id}`, { checked: [[999, "v"]], names: [], result: {} })).status, 409);
	assert.deepEqual((await admin(`correct/${again.id}`, { checked: [[all[0], "v2"]], names: [[all[0], "Zwerg"], [all[2], "Fremd"]], result: {} })).json, { corrected: 1 });
	assert.deepEqual(await closed(all[0]), [[all[0], "v2"]]);
	const names = Object.fromEntries((await admin(`names/${reel}`)).json);
	assert.deepEqual([names[all[0]], names[all[2]]], ["Zwerg", "Zwarg"]); // only the corrected frame
	assert.equal((await call("/stats.json")).json.frames_agreed, agreed); // still counted once
	assert.equal((await admin(`names/${reel}`)).json.length, 4);
	assert.equal((await mine("finished")).length, 0); // no endless rounds
});

test("bad uploads and public pages", async () => {
	const t = await user("uploads");
	const l = (await lease(t, { kind: "prep" })).json;
	const send = (body) => call(`/api/lease/${l.lease}/submit`, { token: t, body });
	assert.equal((await send({ ...prepBody(["front"]), pages: 2 })).status, 400);
	assert.equal((await send(prepBody(["nonsense"]))).status, 400);
	assert.equal((await send({ ...prepBody(["front"]), junk: "x".repeat(2_100_000) })).status, 413);
	const page = await call("/");
	assert.match(page.text, /anna/);
	assert.match((await call("/join.txt")).text, new RegExp(`--server ${URL_}`));
});
