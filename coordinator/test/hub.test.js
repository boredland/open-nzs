// Runs the real Worker in workerd through `wrangler dev`, with a throwaway state folder.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { TABLES, inserts, row } from "../../tools/kern_vanberg.mjs";
import { sound } from "../src/names.ts";

const PORT = 20000 + Math.floor(Math.random() * 20000);
const URL_ = `http://127.0.0.1:${PORT}`;
const state = mkdtempSync(join(tmpdir(), "open-nzs-test-"));
let dev, github, refuse = false, log = "";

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

const SCAN = "/A3340-MFOK/A3340-MFOK-H0030%60/A3340-MFOK-H0030%60.pdf";
const PDF = Buffer.from(Uint8Array.from({ length: 150_000 }, (_, i) => (i * 7 + (i >> 8)) % 256));
const CROP = [0.1, 0.1, 0.9, 0.9];
const prepBody = (kinds) => ({ pages: kinds.length, bytes: 1, sha256: "a".repeat(64), frames: kinds.map((k) => k === "front" ? [k, CROP, 0.02] : k === "hand" ? ["front", CROP, 0.98] : [k, CROP]) });
const readBody = (items, cards = [{ nachname: "Zwarg", evil: "x" }], more = {}) => ({
	results: Object.fromEntries(items.map((i) => [i.id, Object.fromEntries(i.frames.map((f) => [f.frame, { cards, ...more }]))])),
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
		if (req.url === SCAN) { // the archive's bucket
			const [a, b] = /bytes=(\d+)-(\d+)/.exec(req.headers.range).slice(1).map(Number);
			if (a >= PDF.length) return res.writeHead(416).end();
			return res.writeHead(206, { "Content-Range": `bytes ${a}-${Math.min(b, PDF.length - 1)}/${PDF.length}` }).end(PDF.subarray(a, b + 1));
		}
		if (req.url.endsWith(".pdf")) return res.writeHead(404).end();
		const reply = { "/login/device/code": { device_code: "d", user_code: "AB-12", verification_uri: "https://github.com/login/device", interval: 1 },
			"/login/oauth/access_token": { access_token: "gh-secret" }, "/user": { login: "octo", id: 7 } }[req.url];
		if (req.url === "/user") assert.equal(req.headers.authorization, "Bearer gh-secret");
		res.setHeader("Content-Type", "application/json");
		if (refuse) res.statusCode = 400;
		res.end(JSON.stringify(refuse ? { error: "device_flow_disabled" } : reply));
	}).listen(0, "127.0.0.1");
	await new Promise((r) => github.once("listening", r));
	const lead = (folder, reel, frame, card, name, first, born, nr, home = "") => row(folder, reel, frame, card, [name, first, born, "\\N", "Arb.\tx", nr, "", home, "", "", "", ""]);
	const leads = [lead("ok", "H0030`", "1", 1, "Meier", "Karl", "30.07.1884", "8970208"), lead("ok", "H0030`", "7", 2, "Meyer", "Karl-Heinz", "04.1901", "55", "Bad Köln"), lead("ok", "H0030`", "8", 1, "Au", "Ida", "1901", "9", "Ulm"), lead("ok", "H0030`", "8", 2, "Auer", "Ida", "1902", "10"),
		lead("zk", "A0001", "12", 1, "O'Meier; DROP TABLE leads", "Ida", "\\N", "\\N"), lead("zk", "A0001", "13", 1, "\\N", "\\N", "", "")].filter(Boolean);
	assert.equal(leads.length, 5); // without a name there is nothing to find
	writeFileSync(join(state, "leads.sql"), TABLES + [...inserts("leads", leads), ...inserts("sounds", leads.map((l) => [sound(l[3]), l[3]]))].join(""));
	execFileSync("npx", ["wrangler", "d1", "execute", "LEADS", "--local", "--persist-to", state, "--file", join(state, "leads.sql")], { stdio: ["ignore", "ignore", "inherit"], env: { ...process.env, WRANGLER_SEND_METRICS: "false" } });
	const gh = `http://127.0.0.1:${github.address().port}`;
	const vars = { ADMIN_TOKEN: "test-admin", DEV_LOGIN: "1", OWNER: "Olga", LEASE_SECONDS: "3", GITHUB_CLIENT_ID: "x", GITHUB_URL: gh, GITHUB_API_URL: gh, SCANS_URL: gh };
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
	refuse = true;
	const no = await call("/auth/start", { body: { agree_cc0: true } });
	refuse = false;
	assert.equal(no.status, 502);
	assert.match(no.json.error, /device_flow_disabled/);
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
	assert.equal((await call(`/api/lease/${la.lease}/submit`, { token: a, body: readBody(la.items, [{ nachname: "Zwarg", evil: "x", austritt: "1.5.35" }], { notes: true }) })).status, 200);
	assert.equal((await call(`/api/lease/${la.lease}/submit`, { token: a, body: readBody(la.items) })).status, 409); // no replay
	assert.equal((await lease(a, { kind: "read", model: "gemma" })).status, 404); // same person, other model
	await call(`/api/lease/${lb.lease}/submit`, { token: b, body: readBody(lb.items) });

	const stored = (await admin(`submission/${la.lease}`)).json;
	assert.equal(stored.work.filter((w) => w.task === null).length, 1);
	assert.equal(JSON.stringify(stored.data).includes("evil"), false);
	const kept = Object.values(stored.data.results[la.items[0].id])[0];
	assert.deepEqual(kept, { cards: [{ nachname: "Zwarg", austritt: "1.5.35" }], notes: true }); // the judge sees who was asked for notes
	assert.equal("notes" in Object.values((await admin(`submission/${lb.lease}`)).json.data.results[lb.items[0].id])[0], false);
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
	// Limits are per kind: a reel can be prepared meanwhile.
	assert.equal((await lease(t, { kind: "prep" })).status, 200); // one of the reels an earlier test gave up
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
	const second = await lease(h, { kind: "read", model: "opencode-go/qwen4-max", groups: 12 });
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
	assert.match((await call("/")).text, /<h1>/);
	assert.match((await call("/de/")).text, /<html lang="de"/);
	assert.match((await call("/how/")).text, /<html lang="en"[^]*id="sources"/);
	assert.match((await call("/de/how/")).text, /<html lang="de"[^]*id="sources"/);
	assert.match((await call("/review/")).text, /review\.js/);
	assert.match((await call("/join.txt")).text, new RegExp(`--server ${URL_}[^]*${URL_}/how/|${URL_}/how/[^]*--server ${URL_}`));
});

const browser = async (handle) => {
	const r = await fetch(`${URL_}/auth/dev`, { method: "POST", body: JSON.stringify({ handle, agree_cc0: true, web: true }) });
	const set = r.headers.get("set-cookie");
	assert.match(set, /HttpOnly/);
	assert.match(set, /SameSite=Strict/);
	assert.deepEqual(await r.json(), { handle }); // scripts never see the token
	return async (path, body, origin = URL_) => {
		const a = await fetch(URL_ + path, { method: body ? "POST" : "GET", body: body && JSON.stringify(body), headers: { Cookie: set.split(";")[0], ...(origin && { Origin: origin }) } });
		return { status: a.status, json: await a.json() };
	};
};

test("review page: two people, passing, credit", async () => {
	const id = "A3340-MFOK-T0020-00007", field = (open) => ({ open, value: "Zwarg", choices: ["Zwarg", "Zwang"] });
	const image = Buffer.from("jpeg").toString("base64");
	const cards = [{ fields: { nachname: field(true), vorname: field(true), geb_datum: field(false) } }];
	assert.equal((await call(`/admin/review/${id}`, { body: { cards, image } })).status, 401);
	assert.equal((await admin("review/evil", { cards, image })).status, 400);
	assert.equal((await admin(`review/${id}`, { cards: [{ fields: { nachname: field(false) } }], image })).status, 400); // nothing asked
	assert.equal((await admin(`review/${id}`, { cards, image })).status, 200);
	assert.equal((await call(`/card/${id}`)).text, "jpeg");
	assert.equal((await call("/card/submissions")).status, 404);

	const look = (await call("/review/next")).json; // without an account: look only
	assert.deepEqual([look.handle, look.image.id], [null, id]);
	assert.equal((await call(`/api/review/${id}`, { body: { card: 0, field: "nachname", value: "Zwarg" } })).status, 401);

	const client = await user("rosa");
	const [rosa, sven, tilda, uwe] = await Promise.all(["rosa", "sven", "tilda", "uwe"].map(browser));
	assert.equal((await call("/api/me", { token: client })).status, 200); // the browser did not sign the client out
	const say = (who, field, value, card = 0) => who(`/api/review/${id}`, { card, field, value });
	assert.equal((await rosa(`/api/review/${id}`, { card: 0, field: "nachname", value: "x" }, "https://evil.example")).status, 403);
	assert.equal((await rosa(`/api/review/${id}`, { card: 0, field: "nachname", value: "x" }, null)).status, 403);
	assert.equal((await say(rosa, "geb_datum", "1.1.02")).status, 400); // was not asked
	assert.equal((await say(rosa, "nachname", "Zwarg", 1)).status, 400);
	assert.deepEqual((await say(rosa, "nachname", "Zwang")).json, { left: 1 });
	assert.deepEqual((await admin("review")).json, []); // begun only
	assert.deepEqual((await rosa("/review/next")).json.image.mine, [{ card: 0, field: "nachname", value: "Zwang" }]);
	assert.deepEqual((await say(rosa, "nachname", "Zwarg")).json, { left: 1 });
	assert.deepEqual((await say(rosa, "vorname", "Erich")).json, { left: 0 });
	assert.equal((await rosa("/review/next")).json.image, null); // not the same image twice

	assert.equal((await sven(`/api/review/${id}`, { pass: true })).status, 200);
	assert.equal((await sven("/review/next")).json.image, null);
	assert.deepEqual((await say(tilda, "", "no_card")).json, { left: 0 });
	assert.deepEqual((await say(tilda, "nachname", "Zwarg")).json, { left: 1 }); // changed their mind
	assert.deepEqual((await say(tilda, "vorname", "Emil")).json, { left: 0 });
	assert.equal((await uwe("/review/next")).json.image, null); // two answers are in
	const [row] = (await admin("review")).json;
	assert.deepEqual([row.id, row.need, row.answers.length], [id, 2, 4]);
	await admin(`review/${id}/need`, { need: 3 });
	assert.equal((await uwe("/review/next")).json.image.id, id);

	const me = row.answers.find((a) => a.handle === "rosa").user;
	await admin(`review/${id}/close`, { credits: [me] });
	await admin(`review/${id}/close`, { credits: [me] }); // counts once
	assert.equal((await say(uwe, "vorname", "Erich")).status, 409);
	const s = (await call("/stats.json")).json;
	assert.deepEqual([s.images_to_review, s.images_reviewed, s.board.find((x) => x.handle === "rosa").reviewed], [0, 1, 1]);
	await rosa("/api/signout", {});
	assert.equal((await rosa("/api/me")).status, 401);
	assert.equal((await call("/api/me", { token: client })).status, 200);
});

test("corrections from the viewer", async () => {
	const reel = "A3340-MFOK-C0001", id = `${reel}-00004.17`;
	const [vera, wim, xenia] = await Promise.all(["vera", "wim", "xenia"].map(browser));
	const fix = (who, value, more = {}) => who("/api/correct", { reel, frame: 4, card: 2, field: "wohnort", value, ...more });
	const fields = { nachname: ["Zwarg", "agreed"], wohnort: ["Colditz", "agreed"], gau: [null, "unreadable"] };
	await admin(`search/${reel}`, { from: 0, to: 99999, cards: [{ frame: 4, card: 1, born: null, fields }, { frame: 4, card: 2, born: null, fields }] });
	assert.equal((await call("/api/correct", { body: { reel, frame: 4, card: 2, field: "wohnort", value: "x" } })).status, 401);
	assert.equal((await fix(vera, "Leisnig", { frame: 5 })).status, 404); // not published
	for (const bad of [{ field: "evil" }, { value: 7 }, { value: "x".repeat(201) }, { value: "Colditz " }, { field: "gau", value: "[unclear]" }, { field: "strasse", value: "" }]) assert.equal((await fix(vera, "Leisnig", bad)).status, 400);

	assert.equal((await fix(vera, "Leipzig")).status, 200);
	assert.equal((await fix(vera, "Leisnig")).status, 200); // changed their mind
	const seen = async () => (await call(`/cards/${reel}/4`)).json.undecided;
	assert.deepEqual(await seen(), [[2, "wohnort"]]);
	assert.deepEqual((await admin("suggestions")).json, [{ reel, frame: 4, card: 2, field: "wohnort", values: ["Leisnig"] }]);
	const cards = [{ fields: {} }, { fields: { wohnort: { open: true, value: "Colditz", choices: ["Leisnig", "Colditz"] } } }];
	const ask = (b) => admin("suggestions", { id, reel, frame: 4, card: 2, field: "wohnort", cards, image: "", ...b });
	assert.equal((await ask({ card: 1 })).status, 400);
	assert.equal((await ask({ id: `${reel}-00004` })).status, 400);
	assert.equal((await ask({})).status, 200);
	assert.deepEqual((await admin("suggestions")).json, []);
	assert.equal((await call(`/card/${id}`)).status, 200);

	const mine = async () => (await admin("review")).json.find((r) => r.id === id).answers.map((a) => [a.handle, a.card, a.value]);
	assert.deepEqual(await mine(), [["vera", 1, "Leisnig"]]); // the suggestion counts as an answer
	assert.equal((await wim("/review/next")).json.image.id, id);
	assert.equal((await wim(`/api/review/${id}`, { card: 1, field: "", value: "no_card" })).status, 400);
	assert.deepEqual((await wim(`/api/review/${id}`, { card: 1, field: "wohnort", value: "Leisnig" })).json, { left: 0 });
	await fix(xenia, "Leißnig"); // the question is open already
	assert.deepEqual((await admin("suggestions")).json, []);
	assert.equal((await mine()).length, 3);
	await admin(`review/${id}/close`, { credits: [] });
	assert.deepEqual(await seen(), []);
	await fix(vera, "Leipzig"); // later again: a new question
	assert.equal((await admin("suggestions")).json.length, 1);
	assert.equal((await ask({ id: `${reel}-00004.18`, cards: null })).status, 200); // put aside
	assert.deepEqual([await seen(), (await admin("suggestions")).json], [[], []]);
	await fix(wim, "Leipzig");
	assert.equal((await seen()).length, 1);
	const { id: wimId } = (await admin("table/users")).json.find((u) => u.handle === "wim");
	assert.equal((await admin(`block/${wimId}`, {})).status, 200); // a blocked person's suggestion no longer shows
	assert.deepEqual(await seen(), []);
	assert.equal((await admin("files?prefix=review/A3340-MFOK-C0001")).json.files.length, 1);
});

test("backup and public files", async () => {
	const users = (await admin("table/users")).json;
	assert.ok(users.length > 5 && users.every((u) => u.handle && !Object.keys(u).some((k) => k.includes("hash"))));
	assert.equal((await admin("table/users?offset=5000")).json.length, 0);
	assert.equal((await admin("table/sqlite_master")).status, 400);
	assert.equal((await call("/admin/table/users")).status, 401);
	assert.ok((await admin("tables")).json.includes("review_answers"));

	assert.equal((await admin("restore", { step: "begin" })).status, 409); // in use
	assert.equal((await admin("restore", { step: "rows", table: "users", rows: [] })).status, 409);
	const file = (key, text) => admin("restore-file", { key, data: Buffer.from(text).toString("base64") });
	assert.equal((await file("../x.json", "{}")).status, 400);
	assert.deepEqual((await file("submissions/abc.json", "{}")).json, { saved: true });
	assert.deepEqual((await file("submissions/abc.json", "[]")).json, { saved: false });
	assert.ok((await admin("files")).json.files.some(([k, size]) => k === "submissions/abc.json" && size === 2));
	assert.equal((await admin("file?key=submissions/abc.json")).text, "{}");

	assert.equal((await call("/data/cards.csv")).status, 404); // nothing published yet
	assert.equal((await admin("publish/evil.html", {})).status, 400);
	assert.equal((await call("/admin/publish/info.json", { body: {} })).status, 401);
	const sick = await call("/health");
	assert.equal(sick.status, 503);
	assert.match(sick.json.problems.join(), /backup/);
	await admin("pending"); // the judge is in touch
	await admin("publish/info.json", { made: new Date().toISOString().slice(0, 10) });
	const well = await call("/health");
	assert.deepEqual([well.status, well.json.ok, well.json.problems], [200, true, []]);
	await admin("publish/info.json", { made: new Date(Date.now() - 31 * 3_600_000).toISOString() });
	assert.equal((await call("/health")).status, 503);
	assert.equal((await admin("publish/info.json", { cards: 3 })).status, 200);
	assert.deepEqual((await call("/data/info.json")).json, { cards: 3 });
	assert.equal((await call("/data/constructor")).status, 404);
});

test("the viewer finds cards and passes scans through", async () => {
	const reel = "A3340-MFOK-H0030%60";
	const get = async (q) => (await call(`/search?${new URLSearchParams(q)}`)).json;
	const found = async (q) => (await get(q)).hits.map((h) => h.fields.nachname[0]);
	assert.deepEqual(await get({ surname: "Meier" }), { hits: [], more: false }); // nothing loaded yet
	const card = (frame, nachname, vorname, born, nr, more = {}) => ({ frame, card: 1, born, fields: { nachname: [nachname, "agreed"], vorname: [vorname, "checked"], nsdap_mitgl_nr: [nr, "agreed"], ...more } });
	const cards = [card(1, "Meier", "Karl Heinz", "1884-07-30", "8.970.208", { ortsgr: ["Bad Köstritz", "agreed"] }), card(2, "Mayer", "Anna", "1901-02-03", "12"),
		card(3, "Müller-Weiß", "'; DROP TABLE cards", "1884", "77", { nsdap_mitgl_nr_alt: ["55", "agreed"] }), card(9, "Meierling", "Ida", null, "5")];
	cards[0].files = [{ id: "A1".repeat(16), archive: "nrw", scan: true, several: false },
		{ ref: "HHStAW, 520/01, 19", url: "https://arcinsys.hessen.de/arcinsys/detailAction?detailid=v6029123", archive: "Hessisches Landesarchiv", scan: false },
		{ ref: "R 18, Nr. 5", url: "https://apertus.rlp.de/index.php?PLINK=1&ID=17312594-a780-43ea-bd55-1adf23b9f65e", archive: "Landesarchivverwaltung Rheinland-Pfalz", scan: false },
		{ ref: "StKpolS 7", archive: "Landesarchiv des Saarlandes", scan: false, several: true }];
	const put = (b, r = reel) => admin(`search/${r}`, { from: 0, to: 99999, cards, ...b });
	assert.equal((await put({}, "evil")).status, 400);
	assert.equal((await put({ from: 2 })).status, 400);
	for (const bad of [{ id: "../x" }, { archive: "x" }, { scan: 1 }, { several: "x" }]) assert.equal((await put({ cards: [{ ...cards[1], files: [{ ...cards[0].files[0], ...bad }] }] })).status, 400);
	for (const bad of [{ url: "javascript:alert(1)" }, { url: "https://evil.example/arcinsys/detailAction?detailid=v1" }, { url: "https://arcinsys.hessen.de.evil.example/arcinsys/detailAction?detailid=v1" }, { ref: "<b>x</b>" }, { ref: "" }, { archive: 5 }, { id: "A1".repeat(16) }])
		assert.equal((await put({ cards: [{ ...cards[1], files: [{ ...cards[0].files[1], ...bad }] }] })).status, 400, JSON.stringify(bad));
	assert.equal((await call(`/admin/search/${reel}`, { body: {} })).status, 401);
	assert.equal((await put({})).status, 200);

	assert.deepEqual(await found({ surname: "Meier" }), ["Meier", "Meierling", "Mayer"]); // exact, same start, same sound
	assert.deepEqual(await found({ surname: "muller weiss" }), ["Müller-Weiß"]);
	assert.deepEqual(await found({ surname: "m", first: "heinz" }), ["Meier"]);
	assert.deepEqual(await found({ born: "30.7.84" }), ["Meier"]);
	assert.deepEqual(await found({ born: "1884" }), ["Meier", "Müller-Weiß"]);
	assert.deepEqual(await found({ number: "8970208" }), ["Meier"]);
	assert.deepEqual(await found({ number: "55" }), ["Müller-Weiß"]); // an old number counts too
	assert.deepEqual(await found({ place: "Badkö" }), ["Meier"]);
	assert.deepEqual(await found({ surname: "%" , number: "12" }), ["Mayer"]);
	for (const q of [{}, { surname: "%_" }, { born: "32.1.1900" }, { born: "Mai" }]) assert.equal((await call(`/search?${new URLSearchParams(q)}`)).status, 400);
	assert.equal((await get({ surname: "Meier", skip: "1" })).hits.length, 2);

	await put({ from: 2, to: 5, cards: [cards[1]] }); // only this stretch is replaced
	assert.deepEqual(await found({ surname: "m" }), ["Mayer", "Meier", "Meierling"]);
	assert.equal((await call(`/cards/${reel}/1`)).json.cards[0].fields.ortsgr[0], "Bad Köstritz");
	assert.deepEqual((await call(`/cards/${reel}/1`)).json.cards[0].files, cards[0].files);
	const [mayer] = (await get({ number: "12" })).hits;
	assert.ok(mayer.files.length === 0 && !Object.keys(mayer.fields).some((f) => f.startsWith("+")));
	assert.deepEqual((await call(`/cards/${reel}/3`)).json, { cards: [], undecided: [], leads: [] });

	// Unchecked entries of the Kern & Vanberg dataset, except on images we have published ourselves
	const leads = async (q) => (await call(`/leads?${new URLSearchParams(q)}`)).json;
	const names = async (q) => (await leads(q)).hits.map((h) => h.fields.nachname);
	assert.deepEqual(await names({ surname: "Meier" }), ["Meyer"]);
	assert.deepEqual(await leads({ number: "8970208" }), { hits: [], seen: 1, more: false });
	assert.deepEqual((await leads({ number: "55" })).hits, [{ reel, frame: 7, card: 2, fields: { nachname: "Meyer", vorname: "Karl-Heinz", geb_datum: "04.1901", beruf_stand: "Arb. x", nsdap_mitgl_nr: "55", wohnort: "Bad Köln" } }]);
	assert.deepEqual(await names({ born: "4.1901", first: "heinz", place: "Bad Koeln" }), ["Meyer"]);
	assert.deepEqual(await names({ surname: "Meyer", place: "Arb" }), []); // an occupation is no place
	assert.deepEqual(await names({ surname: "Meyer", place: "öln" }), []); // from the start of a place
	assert.deepEqual(await names({ surname: "Au" }), ["Au"]); // a short name as a whole
	assert.deepEqual(await names({ born: "1901" }), []); // too many
	assert.deepEqual(await names({ surname: "Au", born: "1901" }), ["Au"]);
	assert.deepEqual(await names({ surname: "omeier" }), ["O'Meier; DROP TABLE leads"]);
	assert.deepEqual(await names({ first: "Karl" }), []); // would have to go through all cards
	assert.equal((await call("/leads?born=Mai")).status, 400);
	const seven = (await call(`/cards/${reel}/7`)).json;
	assert.deepEqual([seven.cards, seven.leads.length, seven.leads[0].fields.vorname], [[], 1, "Karl-Heinz"]);
	assert.deepEqual((await call(`/cards/${reel}/1`)).json.leads, []);

	const scan = await fetch(`${URL_}/scan/${reel}/2,0`);
	assert.equal(scan.headers.get("X-Size"), "150000");
	assert.deepEqual(Buffer.from(await scan.arrayBuffer()), Buffer.concat([PDF.subarray(131072), PDF.subarray(0, 65536)]));
	for (const path of [`${reel}/9`, `${reel}/0-5`, "A3340-MFOK-A0001/0", "..%2Fsecret/0", `${reel}/${Array(33).fill(0)}`]) assert.equal((await fetch(`${URL_}/scan/${path}`)).status, 404);
});

test("only the owner reads a card again, with another family", async () => {
	const [o, p] = await Promise.all(["olga", "paul"].map(user));
	await prepare("A3340-MFOK-T0009", 4, p);
	const read = async (token, model) => {
		const l = (await lease(token, { kind: "read", model })).json;
		if (!l.lease) return [];
		await call(`/api/lease/${l.lease}/submit`, { token, body: readBody(l.items) });
		await admin(`verdict/${l.lease}`, { accept: true, gold_right: 4, gold_total: 4 });
		return l.items.map((i) => i.reel);
	};
	assert.ok((await read(o, "claude-sonnet-5-6")).includes("A3340-MFOK-T0009"));
	assert.ok(!(await read(o, "claude-opus-5-6")).includes("A3340-MFOK-T0009")); // same family
	assert.ok((await read(o, "opencode-go/qwen4-max")).includes("A3340-MFOK-T0009"));
	const group = (await admin("ready")).json.find((t) => t.reel === "A3340-MFOK-T0009");
	assert.deepEqual(group.leases.map((l) => [l.family, l.owner]).sort(), [["anthropic", true], ["qwen", true]]);
	assert.equal(new Set(group.leases.map((l) => l.user)).size, 1);
	assert.equal("handle" in group.leases[0], false);
	await admin(`settle/${group.id}`, { open: [], result: {} });
});

test("the owner's readings are made once more, and the old ones count until then for nobody", async () => {
	const reel = "A3340-MFOK-T0010";
	const [o, p, q] = await Promise.all(["olga", "paul", "quin"].map(user));
	await prepare(reel, 4, p);
	const take = async (token, model) => (await lease(token, { kind: "read", model })).json;
	const hand = async (token, l, verdict = { accept: true, gold_right: 4, gold_total: 4 }) => {
		await call(`/api/lease/${l.lease}/submit`, { token, body: readBody(l.items) });
		await admin(`verdict/${l.lease}`, verdict);
	};
	const has = (l) => !!l.items?.some((i) => i.reel === reel);
	const claims = async () => {
		const task = (await admin("table/tasks")).json.find((t) => t.reel === reel && t.kind === "read");
		const all = (await admin("table/claims")).json.filter((c) => c.task_id === task.id);
		return { slots: task.open_slots, states: all.map((c) => `${c.family} ${c.state}`).sort(), leases: all.map((c) => c.lease_id) };
	};
	const first = await take(o, "claude-sonnet-5-6");
	assert.ok(has(first));
	await hand(o, first);

	assert.equal((await admin("again", { family: "anthropic" })).status, 400);
	assert.equal((await admin("again", { family: "anthropic", before: 1, limit: 99 })).json.groups, 0); // read later than that
	assert.equal((await admin("again", { family: "qwen", before: Date.now() + 1000, limit: 99 })).json.groups, 0);
	assert.ok((await admin("again", { family: "anthropic", before: Date.now() + 1000, limit: 99 })).json.groups >= 1);
	assert.equal((await admin("again", { family: "anthropic", before: Date.now() + 1000, limit: 99 })).json.groups, 0); // once only
	assert.deepEqual(await claims(), { slots: 2, states: ["anthropic old"], leases: [first.lease] });

	const second = await take(o, "claude-sonnet-5-6");
	assert.ok(has(second));
	await hand(o, second, { accept: false, reason: "no" }); // a rejected reading leaves the old one on record
	assert.deepEqual(await claims(), { slots: 2, states: ["anthropic old"], leases: [first.lease] });
	const third = await take(o, "claude-sonnet-5-6");
	assert.ok(has(third));
	await hand(o, third);
	assert.deepEqual(await claims(), { slots: 1, states: ["anthropic accepted"], leases: [third.lease] });
	assert.ok(!has(await take(o, "claude-sonnet-5-6"))); // and not a third time

	const other = await take(q, "Qwen4-35B");
	assert.ok(has(other));
	await hand(q, other);
	const group = (await admin("ready")).json.find((t) => t.reel === reel);
	assert.deepEqual(group.leases.map((l) => l.lease).sort(), [third.lease, other.lease].sort());
	assert.equal((await admin("again", { family: "anthropic", before: Date.now() + 1000, limit: 99 })).json.groups, 0); // two readings: left alone
	await admin(`settle/${group.id}`, { open: [], result: {} });
});
