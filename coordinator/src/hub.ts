import { DurableObject } from "cloudflare:workers";
import families from "../../client/src/kartei/families.json";
import strong from "../../client/src/kartei/strong.json";

export interface Env {
	HUB: DurableObjectNamespace<Hub>;
	RESULTS: R2Bucket;
	SEARCH: D1Database;
	LEADS: D1Database;
	SCANS_URL?: string; // tests point this at a fake archive
	ADMIN_TOKEN?: string;
	GITHUB_CLIENT_ID?: string;
	GITHUB_URL?: string; // tests point these at a fake GitHub
	GITHUB_API_URL?: string;
	DEV_LOGIN?: string;
	OWNER?: string; // handle of the one person who may read a card again with a model of another family
	LEASE_SECONDS?: string; // tests shorten the lease
}

export type Kind = "prep" | "read";
export interface FrameRef {
	frame: number;
	crop: number[];
}
export interface Item {
	id: string;
	reel: string;
	frames?: FrameRef[];
}
interface Work extends Item {
	task: string | null; // null: a hidden test group
}
export interface User {
	id: string;
	handle: string;
	trust: "new" | "blocked" | "house"; // house: the project's own test readers, not shown on the board
}

/** An error the client should see. RPC keeps only the message, so the status goes in front. */
export const fail = (status: number, message: string): never => {
	throw new Error(`${status}|${message}`);
};

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const GROUP = 4; // frames per read group; test groups have the same size
const GROUPS_PER_LEASE = 12;
const MAX_READINGS = 4;
/** Frames read in a reel before its groups are judged: a surname is checked against its neighbours on film. */
const NEIGHBOURS = 20;
const REVIEWS_PER_DAY = 3000;
const SUGGESTIONS_PER_DAY = 500;
/** Everything worth keeping. Rows that point to others come first, so a copy made while people work has no loose ends. */
export const BACKUP = ["suggestions", "claims", "names", "finals", "checked", "gold_seen", "counts", "review_answers", "review_seen", "review", "leases", "tasks", "users"];
const MAX_PREP_LEASES = 8; // whole-reel downloads from NARA at the same time

export function familyOf(model: string): string {
	const name = model.toLowerCase();
	for (const [key, family] of Object.entries(families)) if (name.includes(key)) return family;
	return fail(400, `unknown model family: ${model}`);
}

/** Models good enough for handwriting. Measured, see docs/model.md. */
export const isStrong = (model: string) => strong.some((s) => model.toLowerCase().includes(s));

const id = () => {
	const b = crypto.getRandomValues(new Uint8Array(15));
	return Array.from(b, (x) => "0123456789abcdefghjkmnpqrstvwxyz"[x % 32]).join("");
};

/**
 * All shared state. Queries on ctx.storage.sql are synchronous, so a method without
 * `await` runs start to finish without another request in between. Keep it that way:
 * an await inside a lease decision would allow handing the same work out twice.
 */
export class Hub extends DurableObject<Env> {
	private sql = this.ctx.storage.sql;

	constructor(ctx: DurableObjectState, env: Env) {
		super(ctx, env);
		this.sql.exec(`
			CREATE TABLE IF NOT EXISTS users (
				id TEXT PRIMARY KEY, handle TEXT NOT NULL UNIQUE COLLATE NOCASE, github_id INTEGER UNIQUE,
				token_hash TEXT UNIQUE, trust TEXT NOT NULL DEFAULT 'new', agreed_at INTEGER NOT NULL,
				created_at INTEGER NOT NULL);
			CREATE TABLE IF NOT EXISTS tasks (
				id TEXT PRIMARY KEY, kind TEXT NOT NULL, reel TEXT NOT NULL, frames TEXT,
				needed INTEGER NOT NULL, open_slots INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'open',
				priority INTEGER NOT NULL DEFAULT 0, shuffle INTEGER NOT NULL,
				hand INTEGER NOT NULL DEFAULT 0, crops TEXT); -- crops: all frames, while frames lists those still open
			CREATE INDEX IF NOT EXISTS tasks_next ON tasks (kind, priority, shuffle) WHERE open_slots > 0;
			CREATE INDEX IF NOT EXISTS tasks_reel ON tasks (reel, kind);
			CREATE INDEX IF NOT EXISTS tasks_status ON tasks (kind, status);
			CREATE TABLE IF NOT EXISTS leases (
				id TEXT PRIMARY KEY, user_id TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL,
				family TEXT NOT NULL, model TEXT NOT NULL, work TEXT NOT NULL, created_at INTEGER NOT NULL,
				expires_at INTEGER NOT NULL, latest INTEGER NOT NULL, r2_key TEXT, reason TEXT,
				gold_right INTEGER, gold_total INTEGER, submitted_at INTEGER);
			CREATE INDEX IF NOT EXISTS leases_status ON leases (status, expires_at);
			CREATE INDEX IF NOT EXISTS leases_user ON leases (user_id, status);
			CREATE TABLE IF NOT EXISTS claims (
				task_id TEXT NOT NULL, lease_id TEXT NOT NULL, user_id TEXT NOT NULL, family TEXT NOT NULL,
				state TEXT NOT NULL, PRIMARY KEY (task_id, lease_id));
			CREATE INDEX IF NOT EXISTS claims_lease ON claims (lease_id);
			CREATE TABLE IF NOT EXISTS gold (
				id TEXT PRIMARY KEY, reel TEXT NOT NULL, frames TEXT NOT NULL, hand INTEGER NOT NULL DEFAULT 0);
			CREATE TABLE IF NOT EXISTS gold_seen (
				user_id TEXT NOT NULL, gold_id TEXT NOT NULL, PRIMARY KEY (user_id, gold_id));
			CREATE TABLE IF NOT EXISTS names (
				reel TEXT NOT NULL, frame INTEGER NOT NULL, name TEXT NOT NULL, task TEXT NOT NULL,
				PRIMARY KEY (reel, frame, name)) WITHOUT ROWID;
			CREATE TABLE IF NOT EXISTS finals (reel TEXT PRIMARY KEY) WITHOUT ROWID;
			CREATE TABLE IF NOT EXISTS checked ( -- frames a person decided; version tells whether an answer changed
				reel TEXT NOT NULL, frame INTEGER NOT NULL, version TEXT NOT NULL, PRIMARY KEY (reel, frame)) WITHOUT ROWID;
			CREATE TABLE IF NOT EXISTS review ( -- images with questions for people, made by the judge
				id TEXT PRIMARY KEY, reel TEXT NOT NULL, cards TEXT NOT NULL, asks TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open',
				need INTEGER NOT NULL DEFAULT 2);
			CREATE INDEX IF NOT EXISTS review_open ON review (status);
			CREATE TABLE IF NOT EXISTS review_answers (
				id TEXT NOT NULL, user_id TEXT NOT NULL, card INTEGER NOT NULL, field TEXT NOT NULL, value TEXT NOT NULL,
				at INTEGER NOT NULL, PRIMARY KEY (id, user_id, card, field)) WITHOUT ROWID;
			CREATE INDEX IF NOT EXISTS review_answers_user ON review_answers (user_id, at);
			CREATE TABLE IF NOT EXISTS review_seen ( -- who is through with an image; passed: without answering all of it
				id TEXT NOT NULL, user_id TEXT NOT NULL, passed INTEGER NOT NULL, PRIMARY KEY (id, user_id)) WITHOUT ROWID;
			CREATE TABLE IF NOT EXISTS suggestions ( -- corrections from the viewer; review_id: the question made from it, '' if it no longer fits
				reel TEXT NOT NULL, frame INTEGER NOT NULL, card INTEGER NOT NULL, field TEXT NOT NULL, user_id TEXT NOT NULL,
				value TEXT NOT NULL, at INTEGER NOT NULL, review_id TEXT, PRIMARY KEY (reel, frame, card, field, user_id)) WITHOUT ROWID;
			CREATE INDEX IF NOT EXISTS suggestions_new ON suggestions (at) WHERE review_id IS NULL;
			CREATE TABLE IF NOT EXISTS counts (name TEXT PRIMARY KEY, n INTEGER NOT NULL);
		`);
		for (const table of ["tasks", "gold"]) { // databases from before cards were told apart
			if (!this.all<{ name: string }>(`PRAGMA table_info(${table})`).some((c) => c.name === "hand")) {
				this.sql.exec(`ALTER TABLE ${table} ADD COLUMN hand INTEGER NOT NULL DEFAULT 0`);
			}
		}
		if (!this.all<{ name: string }>("PRAGMA table_info(tasks)").some((c) => c.name === "crops")) {
			this.sql.exec("ALTER TABLE tasks ADD COLUMN crops TEXT");
			this.sql.exec("UPDATE tasks SET crops = frames");
		}
		if (!this.all<{ name: string }>("PRAGMA table_info(names)").some((c) => c.name === "task")) {
			this.sql.exec("ALTER TABLE names ADD COLUMN task TEXT NOT NULL DEFAULT ''");
		}
		if (!this.all<{ name: string }>("PRAGMA table_info(users)").some((c) => c.name === "web_hash")) {
			this.sql.exec("ALTER TABLE users ADD COLUMN web_hash TEXT"); // the browser signs in apart from the client
			this.sql.exec("ALTER TABLE users ADD COLUMN reviewed INTEGER NOT NULL DEFAULT 0");
		}
		this.sql.exec("CREATE UNIQUE INDEX IF NOT EXISTS users_web ON users (web_hash)");
	}

	private one<T>(query: string, ...args: SqlStorageValue[]): T | undefined {
		return this.sql.exec(query, ...args).toArray()[0] as T | undefined;
	}
	private all<T>(query: string, ...args: SqlStorageValue[]): T[] {
		return this.sql.exec(query, ...args).toArray() as T[];
	}

	// --- people -------------------------------------------------------------

	userByToken(tokenHash: string): User | null {
		return this.one<User>("SELECT id, handle, trust FROM users WHERE token_hash = ?1 OR web_hash = ?1", tokenHash) ?? null;
	}

	/** Signing in again replaces the old token. The browser and the client each have their own. */
	signIn(handle: string, githubId: number | null, tokenHash: string, web = false): void {
		const now = Date.now();
		const column = web ? "web_hash" : "token_hash";
		this.ctx.storage.transactionSync(() => {
			const known =
				githubId === null
					? this.one<{ id: string }>("SELECT id FROM users WHERE handle = ? AND github_id IS NULL", handle)
					: this.one<{ id: string }>("SELECT id FROM users WHERE github_id = ?", githubId);
			// GitHub names can be renamed and reused; the number is the identity.
			const holder = this.one<{ id: string }>("SELECT id FROM users WHERE handle = ?", handle);
			if (holder && holder.id !== known?.id) {
				if (githubId === null) fail(409, "that name is taken");
				this.sql.exec("UPDATE users SET handle = handle || '-' || substr(id, 1, 6) WHERE id = ?", holder.id);
			}
			if (known) {
				this.sql.exec(`UPDATE users SET handle = ?, ${column} = ? WHERE id = ?`, handle, tokenHash, known.id);
			} else {
				this.sql.exec(
					`INSERT INTO users (id, handle, github_id, ${column}, agreed_at, created_at) VALUES (?, ?, ?, ?, ?, ?)`,
					id(), handle, githubId, tokenHash, now, now,
				);
			}
		});
	}

	signOut(user: User): void {
		this.sql.exec("UPDATE users SET web_hash = NULL WHERE id = ?", user.id);
	}

	// --- questions for people -------------------------------------------------

	/** An image this person has not been through yet. Without a person: any open one, to look at. */
	reviewNext(user: User | null): { id: string; cards: unknown; mine: unknown[] } | null {
		if (user?.trust === "blocked") fail(403, "this account is blocked");
		const me = user?.id ?? "";
		// What the person has begun comes first, then what others have answered, as it is closest to done.
		const row = this.one<{ id: string; cards: string }>(
			`SELECT r.id, r.cards FROM review r
			 LEFT JOIN (SELECT id, count(*) FILTER (WHERE passed = 0) n, max(user_id = ?1) mine FROM review_seen GROUP BY id) s ON s.id = r.id
			 WHERE r.status = 'open' AND coalesce(s.n, 0) < r.need AND coalesce(s.mine, 0) = 0
			 ORDER BY EXISTS (SELECT 1 FROM review_answers a WHERE a.id = r.id AND a.user_id = ?1) DESC,
			   ${user ? "coalesce(s.n, 0) DESC," : ""} json_array_length(r.asks), random() LIMIT 1`, me);
		return row ? { id: row.id, cards: JSON.parse(row.cards), mine: this.all(
			"SELECT card, field, value FROM review_answers WHERE id = ? AND user_id = ?", row.id, me) } : null;
	}

	/** Keep one answer. Field "" with value "no_card" stands for the whole card. Returns how many questions are left. */
	reviewAnswer(user: User, name: string, card: number, field: string, value: string): number {
		if (user.trust === "blocked") fail(403, "this account is blocked");
		const asks = this.asks(name);
		// Corrections (their names end in .number) ask about one field, never about the whole card.
		const known = field === "" ? value === "no_card" && !name.includes(".") && asks.some(([c]) => c === card) : asks.some(([c, f]) => c === card && f === field);
		if (!known) fail(400, "that was not asked");
		const now = Date.now();
		const today = this.one<{ n: number }>("SELECT count(*) n FROM review_answers WHERE user_id = ? AND at > ?", user.id, now - 24 * HOUR)!.n;
		if (today >= REVIEWS_PER_DAY) fail(429, "that is enough for one day, thank you");
		return this.ctx.storage.transactionSync(() => {
			// "Not a card" and answers about its fields exclude each other.
			this.sql.exec(`DELETE FROM review_answers WHERE id = ? AND user_id = ? AND card = ? AND ${field ? "field = ''" : "field != ''"}`,
				name, user.id, card);
			this.sql.exec("INSERT OR REPLACE INTO review_answers VALUES (?, ?, ?, ?, ?, ?)", name, user.id, card, field, value, now);
			const given = this.all<{ card: number; field: string }>(
				"SELECT card, field FROM review_answers WHERE id = ? AND user_id = ?", name, user.id);
			const left = asks.filter(([c, f]) => !given.some((g) => g.card === c && (g.field === f || g.field === ""))).length;
			if (left) this.sql.exec("DELETE FROM review_seen WHERE id = ? AND user_id = ? AND passed = 0", name, user.id);
			else this.sql.exec("INSERT OR REPLACE INTO review_seen VALUES (?, ?, 0)", name, user.id);
			return left;
		});
	}

	/** Leave an image to others. Answers already given to it do not count. */
	reviewPass(user: User, name: string): void {
		this.asks(name);
		this.sql.exec("INSERT OR IGNORE INTO review_seen VALUES (?, ?, 1)", name, user.id);
	}

	private asks(name: string): [number, string][] {
		const r = this.one<{ asks: string; status: string }>("SELECT asks, status FROM review WHERE id = ?", name);
		if (!r) return fail(404, "no such image");
		return r.status === "open" ? JSON.parse(r.asks) : fail(409, "this image is settled already");
	}

	reviewAdd(name: string, reel: string, cards: { fields: Record<string, { open: boolean }> }[]): void {
		const asks = cards.flatMap((c, i) => Object.entries(c.fields).filter(([, f]) => f.open).map(([f]) => [i, f]));
		if (!asks.length) fail(400, "nothing is asked");
		this.sql.exec("INSERT OR IGNORE INTO review (id, reel, cards, asks) VALUES (?, ?, ?, ?)",
			name, reel, JSON.stringify(cards), JSON.stringify(asks));
	}

	// --- corrections suggested in the viewer ----------------------------------

	/** Keep a suggestion. It is the person's answer to a question that the judge puts on the review page. */
	suggest(user: User, reel: string, frame: number, card: number, field: string, value: string): void {
		if (user.trust === "blocked") fail(403, "this account is blocked");
		const now = Date.now();
		const today = this.one<{ n: number }>("SELECT count(*) n FROM suggestions WHERE user_id = ? AND at > ?", user.id, now - 24 * HOUR)!.n;
		if (today >= SUGGESTIONS_PER_DAY) fail(429, "that is enough for one day, thank you");
		this.ctx.storage.transactionSync(() => {
			const asked = this.one<{ id: string }>(
				`SELECT r.id FROM suggestions s JOIN review r ON r.id = s.review_id AND r.status = 'open'
				 WHERE s.reel = ? AND s.frame = ? AND s.card = ? AND s.field = ? LIMIT 1`, reel, frame, card, field)?.id ?? null;
			this.sql.exec("INSERT OR REPLACE INTO suggestions VALUES (?, ?, ?, ?, ?, ?, ?, ?)", reel, frame, card, field, user.id, value, now, asked);
			if (asked) this.answerAs(asked, user.id, card - 1, field, value, now);
		});
	}

	private answerAs(name: string, userId: string, card: number, field: string, value: string, at: number): void {
		this.sql.exec("INSERT OR REPLACE INTO review_answers VALUES (?, ?, ?, ?, ?, ?)", name, userId, card, field, value, at);
		this.sql.exec("INSERT OR REPLACE INTO review_seen VALUES (?, ?, 0)", name, userId);
	}

	/** Suggestions that are not a question yet, without telling who made them. */
	suggested(): { reel: string; frame: number; card: number; field: string; values: string[] }[] {
		return this.all<{ reel: string; frame: number; card: number; field: string; list: string }>(
			`SELECT s.reel, s.frame, s.card, s.field, json_group_array(s.value) list FROM suggestions s JOIN users u ON u.id = s.user_id
			 WHERE s.review_id IS NULL AND u.trust != 'blocked' GROUP BY 1, 2, 3, 4 ORDER BY min(s.at) LIMIT 100`,
		).map(({ list, ...s }) => ({ ...s, values: JSON.parse(list) }));
	}

	/** Make a question of a suggestion, or without cards: put the suggestion aside. */
	suggestionAsked(name: string, reel: string, frame: number, card: number, field: string, cards: Parameters<Hub["reviewAdd"]>[2] | null): void {
		this.ctx.storage.transactionSync(() => {
			if (cards) this.reviewAdd(name, reel, cards);
			const mine = this.all<{ user_id: string; value: string; at: number }>(
				"SELECT user_id, value, at FROM suggestions WHERE reel = ? AND frame = ? AND card = ? AND field = ? AND review_id IS NULL", reel, frame, card, field);
			for (const s of cards ? mine : []) this.answerAs(name, s.user_id, card - 1, field, s.value, s.at);
			this.sql.exec("UPDATE suggestions SET review_id = ? WHERE reel = ? AND frame = ? AND card = ? AND field = ? AND review_id IS NULL",
				cards ? name : "", reel, frame, card, field);
		});
	}

	/** Fields of an image with a suggestion that is not decided yet. */
	undecided(reel: string, frame: number): [number, string][] {
		return this.all<{ card: number; field: string }>(
			`SELECT DISTINCT s.card, s.field FROM suggestions s JOIN users u ON u.id = s.user_id LEFT JOIN review r ON r.id = s.review_id
			 WHERE s.reel = ? AND s.frame = ? AND ((s.review_id IS NULL AND u.trust != 'blocked') OR r.status = 'open')`, reel, frame).map((s) => [s.card, s.field]);
	}

	/** Open images that somebody has answered in full, with those answers. */
	reviewAnswers() {
		const rows = this.all<{ id: string; need: number; user: string; handle: string; card: number; field: string; value: string; at: number }>(
			`SELECT r.id, r.need, u.id user, u.handle, a.card, a.field, a.value, a.at
			 FROM review r JOIN review_seen s ON s.id = r.id AND s.passed = 0 JOIN users u ON u.id = s.user_id
			 JOIN review_answers a ON a.id = r.id AND a.user_id = u.id
			 WHERE r.status = 'open' AND u.trust != 'blocked' ORDER BY r.id, a.at LIMIT 5000`);
		const out = new Map<string, { id: string; need: number; answers: object[] }>();
		for (const { id, need, ...a } of rows) {
			if (!out.has(id)) out.set(id, { id, need, answers: [] });
			out.get(id)!.answers.push(a);
		}
		return [...out.values()];
	}

	reviewNeed(name: string, need: number): void {
		this.sql.exec("UPDATE review SET need = ? WHERE id = ?", need, name);
	}

	/** `credits` lists the people whose answers were accepted. */
	reviewClose(name: string, credits: string[]): void {
		this.ctx.storage.transactionSync(() => {
			const done = this.sql.exec("UPDATE review SET status = 'done' WHERE id = ? AND status = 'open'", name);
			if (done.rowsWritten) for (const u of credits) this.sql.exec("UPDATE users SET reviewed = reviewed + 1 WHERE id = ?", u);
		});
	}

	/** Reels whose final check is done and that have groups waiting for a person. */
	waitingReels(): string[] {
		return this.all<{ reel: string }>(
			`SELECT DISTINCT reel FROM tasks WHERE kind = 'read' AND status = 'human' AND reel IN (SELECT reel FROM finals)`).map((r) => r.reel);
	}

	// --- backup -------------------------------------------------------------

	/** Part of a table. Sign-in tokens are left out: after a restore people sign in again. */
	dump(table: string, offset: number): Record<string, SqlStorageValue>[] {
		if (!BACKUP.includes(table)) fail(400, `unknown table ${table}`);
		const columns = this.all<{ name: string }>(`PRAGMA table_info(${table})`).map((c) => c.name).filter((c) => !/_hash$/.test(c));
		return this.all(`SELECT ${columns.join()} FROM ${table} ORDER BY ${columns.join()} LIMIT 2000 OFFSET ?`, offset);
	}

	/** Put saved rows back, in several calls: `begin` needs an empty coordinator, `end` closes it again. */
	restore(step: "begin" | "rows" | "end", table = "", rows: Record<string, SqlStorageValue>[] = []): number {
		return this.ctx.storage.transactionSync(() => {
			const open = this.one("SELECT 1 x FROM counts WHERE name = 'restoring'");
			if (step === "begin") {
				if (this.one("SELECT 1 x FROM tasks LIMIT 1") || this.one("SELECT 1 x FROM users LIMIT 1")) fail(409, "this coordinator is already in use");
				this.sql.exec("INSERT OR IGNORE INTO counts VALUES ('restoring', 1)");
				return 0;
			}
			if (!open) fail(409, "begin first");
			if (step === "end") {
				this.sql.exec("DELETE FROM counts WHERE name = 'restoring'");
				return 0;
			}
			if (!BACKUP.includes(table)) fail(400, `unknown table ${table}`);
			for (const row of rows) {
				const columns = Object.keys(row);
				if (!columns.every((c) => /^[a-z0-9_]+$/.test(c))) fail(400, "bad column");
				this.sql.exec(`INSERT OR REPLACE INTO ${table} (${columns.join()}) VALUES (${columns.map(() => "?").join()})`, ...Object.values(row));
			}
			return rows.length;
		});
	}

	// --- leases -------------------------------------------------------------

	private free(leaseId: string): void {
		this.sql.exec(
			`UPDATE tasks SET open_slots = open_slots + 1 WHERE status = 'open'
			 AND id IN (SELECT task_id FROM claims WHERE lease_id = ?)`, leaseId);
		this.sql.exec("DELETE FROM claims WHERE lease_id = ?", leaseId);
	}

	private expire(): void {
		const late = this.all<{ id: string }>(
			"SELECT id FROM leases WHERE status = 'active' AND expires_at <= ?", Date.now());
		for (const { id } of late) {
			this.free(id);
			this.sql.exec("UPDATE leases SET status = 'expired' WHERE id = ?", id);
		}
	}

	lease(user: User, kind: Kind, model: string, batch: boolean, groups: number) {
		return this.ctx.storage.transactionSync(() => {
			this.expire();
			if (user.trust === "blocked") fail(403, "this account is blocked");
			const mine = this.one<{ active: number; waiting: number }>(
				`SELECT count(*) FILTER (WHERE status = 'active') active,
				        count(*) FILTER (WHERE status = 'submitted') waiting
				 FROM leases WHERE user_id = ? AND kind = ? AND status IN ('active', 'submitted')`, user.id, kind)!;
			// New people wait for a first verdict before they can take much work. Trust and
			// limits are per kind, so preparing a reel does not stop somebody from reading.
			// Reading earns trust only with test cards.
			const known = this.one(`SELECT 1 x FROM leases WHERE user_id = ? AND kind = ? AND status = 'accepted'
				AND (kind = 'prep' OR gold_total > 0) LIMIT 1`, user.id, kind);
			const [maxActive, maxWaiting] = known ? [4, 200] : [1, 3];
			if (mine.active >= maxActive) fail(429, "finish or release your current work first");
			if (mine.waiting >= maxWaiting) fail(429, "your earlier work is still waiting to be checked");

			const family = kind === "read" ? familyOf(model) : "";
			let work: Work[];
			if (kind === "prep") {
				const running = this.one<{ n: number }>(
					"SELECT count(*) n FROM leases WHERE kind = 'prep' AND status = 'active'")!.n;
				if (running >= MAX_PREP_LEASES) return null;
				work = this.all<{ id: string; reel: string }>(
					`SELECT id, reel FROM tasks WHERE kind = 'prep' AND open_slots > 0
					 ORDER BY priority, shuffle LIMIT 1`).map((t) => ({ id: t.id, reel: t.reel, task: t.id }));
			} else {
				work = this.pickRead(user, family, isStrong(model), Math.min(Math.max(1, groups || GROUPS_PER_LEASE), GROUPS_PER_LEASE));
			}
			if (!work.some((w) => w.task)) return null; // never hand out test cards alone

			const now = Date.now();
			const first = Number(this.env.LEASE_SECONDS ?? 1800) * 1000;
			const leaseId = id();
			// The 24-hour batch service cannot answer sooner, so those leases run longer.
			const expires = now + (batch ? 26 * HOUR : first);
			const latest = now + (batch ? 26 * HOUR : 6 * HOUR);
			this.sql.exec(
				`INSERT INTO leases (id, user_id, kind, status, family, model, work, created_at, expires_at, latest)
				 VALUES (?, ?, ?, 'active', ?, ?, ?, ?, ?, ?)`,
				leaseId, user.id, kind, family, model, JSON.stringify(work), now, expires, latest);
			for (const { task } of work) {
				if (!task) continue;
				this.sql.exec("INSERT INTO claims VALUES (?, ?, ?, ?, 'held')", task, leaseId, user.id, family);
				this.sql.exec("UPDATE tasks SET open_slots = open_slots - 1 WHERE id = ?", task);
			}
			const items: Item[] = work.map(({ task: _, ...item }) => item); // never reveal which are tests
			return { lease: leaseId, kind, expires_at: expires, items };
		});
	}

	/** The project owner's second reading counts, marked in the results. Everybody else needs another person to confirm them. */
	private owns(handle: string): boolean {
		return !!this.env.OWNER && handle.toLowerCase() === this.env.OWNER.toLowerCase();
	}

	private pickRead(user: User, family: string, strong: boolean, count: number): Work[] {
		// Handwriting goes to strong models first. Others help with it only as a third voice,
		// choosing between values that strong models read. Disputes come before new cards.
		const rows = this.all<{ id: string; reel: string; frames: string; hand: number }>(
			`SELECT id, reel, frames, hand FROM tasks t WHERE kind = 'read' AND open_slots > 0
			 AND NOT EXISTS (SELECT 1 FROM claims c WHERE c.task_id = t.id AND c.state != 'old'
			                 AND (c.family = ? OR (c.user_id = ? AND NOT ?)))
			 AND (? OR hand = 0 OR needed > 2)
			 ORDER BY priority, ${strong ? "hand DESC," : ""} shuffle LIMIT ?`, family, user.id, this.owns(user.handle) ? 1 : 0, strong ? 1 : 0, count);
		const work: Work[] = rows.map((t) => ({ id: id(), reel: t.reel, frames: JSON.parse(t.frames), task: t.id }));
		if (!work.length) return work;
		// About one group in six is a test, and nobody gets the same test twice.
		for (let n = Math.max(1, Math.round(count / 6)); n > 0; n--) {
			// A test copies the size and kind of an ordinary group, or it would stand out.
			const like = rows[Math.floor(Math.random() * rows.length)];
			const size = JSON.parse(like.frames).length;
			const t = this.one<{ id: string; reel: string; frames: string }>(
				`SELECT id, reel, frames FROM gold g WHERE hand = ? AND json_array_length(frames) >= ?
				 AND NOT EXISTS (SELECT 1 FROM gold_seen s WHERE s.user_id = ? AND s.gold_id = g.id)
				 ORDER BY random() LIMIT 1`, like.hand, size, user.id);
			if (!t) continue;
			this.sql.exec("INSERT INTO gold_seen VALUES (?, ?)", user.id, t.id);
			const at = Math.floor(Math.random() * (work.length + 1));
			work.splice(at, 0, { id: id(), reel: t.reel, frames: JSON.parse(t.frames).slice(0, size), task: null });
		}
		return work;
	}

	private activeLease(user: User, leaseId: string) {
		this.expire();
		const l = this.one<{ status: string; kind: Kind; work: string; expires_at: number; latest: number; model: string }>(
			"SELECT * FROM leases WHERE id = ? AND user_id = ?", leaseId, user.id);
		if (!l) return fail(404, "no such lease");
		if (l.status !== "active") return fail(409, `this lease is ${l.status}`);
		return l;
	}

	heartbeat(user: User, leaseId: string): number {
		const l = this.activeLease(user, leaseId);
		const until = Math.min(l.latest, Math.max(l.expires_at, Date.now() + 20 * MINUTE));
		this.sql.exec("UPDATE leases SET expires_at = ? WHERE id = ?", until, leaseId);
		return until;
	}

	release(user: User, leaseId: string): void {
		this.activeLease(user, leaseId);
		this.ctx.storage.transactionSync(() => {
			this.free(leaseId);
			this.sql.exec("UPDATE leases SET status = 'released' WHERE id = ?", leaseId);
		});
	}

	/** What the lease asked for, so the Worker can validate an upload before storing it. */
	expected(user: User, leaseId: string): { kind: Kind; items: Item[] } {
		const l = this.activeLease(user, leaseId);
		return { kind: l.kind, items: (JSON.parse(l.work) as Work[]).map(({ task: _, ...i }) => i) };
	}

	submit(user: User, leaseId: string, key: string): void {
		this.activeLease(user, leaseId); // checked again: the upload took time
		this.sql.exec("UPDATE leases SET status = 'submitted', r2_key = ?, submitted_at = ? WHERE id = ?",
			key, Date.now(), leaseId);
	}

	mine(user: User) {
		this.expire();
		return {
			handle: user.handle, trust: user.trust,
			leases: this.all(`SELECT id, kind, status, reason, expires_at FROM leases WHERE user_id = ?
				ORDER BY created_at DESC LIMIT 20`, user.id),
		};
	}

	// --- judge --------------------------------------------------------------

	addReels(reels: string[], priority: number): number {
		return this.ctx.storage.transactionSync(() => {
			let added = 0;
			for (const reel of reels) {
				if (this.one("SELECT 1 x FROM tasks WHERE reel = ? AND kind = 'prep'", reel)) continue;
				this.sql.exec(
					"INSERT INTO tasks VALUES (?, 'prep', ?, NULL, 1, 1, 'open', ?, ?, 0, NULL)",
					id(), reel, priority, Math.floor(Math.random() * 2 ** 31));
				added++;
			}
			return added;
		});
	}

	/**
	 * Have the owner's readings from before a moment made once more, for what the instructions did not ask for then.
	 * Only groups that nobody else has read: nothing of them is compared or published yet. The old reading no longer
	 * counts, but stays on record until the new one is accepted. Returns the number of groups.
	 */
	again(family: string, before: number, limit: number): number {
		return this.ctx.storage.transactionSync(() => {
			const groups = this.all<{ task: string; lease: string }>(
				`SELECT c.task_id task, c.lease_id lease FROM claims c JOIN tasks t ON t.id = c.task_id
				 JOIN leases l ON l.id = c.lease_id JOIN users u ON u.id = c.user_id
				 WHERE t.kind = 'read' AND t.status = 'open' AND t.needed = 2 AND t.open_slots = 1
				 AND c.state = 'accepted' AND c.family = ? AND l.created_at < ? AND u.handle = ? COLLATE NOCASE
				 ORDER BY t.priority, t.shuffle LIMIT ?`, family, before, this.env.OWNER ?? "", limit);
			for (const { task, lease } of groups) {
				this.sql.exec("UPDATE claims SET state = 'old' WHERE task_id = ? AND lease_id = ?", task, lease);
				this.sql.exec("UPDATE tasks SET open_slots = 2, priority = -1 WHERE id = ?", task); // before new cards
			}
			return groups.length;
		});
	}

	setGold(groups: { id: string; reel: string; hand: boolean; frames: FrameRef[] }[]): void {
		this.ctx.storage.transactionSync(() => {
			this.sql.exec("DELETE FROM gold");
			for (const g of groups) {
				this.sql.exec("INSERT INTO gold VALUES (?, ?, ?, ?)", g.id, g.reel, JSON.stringify(g.frames), g.hand ? 1 : 0);
			}
		});
	}

	pending() {
		this.expire();
		const now = Date.now(); // noted now and then, so that health() can tell whether the judge is running
		this.sql.exec(`INSERT INTO counts VALUES ('judge_seen', ?1) ON CONFLICT (name) DO UPDATE SET n = ?1 WHERE n < ?1 - ${5 * MINUTE}`, now);
		return this.all<{ work: string }>(
			`SELECT l.id, l.kind, l.model, l.family, l.work, l.r2_key, u.id user_id, u.handle, u.trust,
			   (SELECT coalesce(sum(gold_right), 0) FROM leases p WHERE p.user_id = l.user_id AND p.model = l.model) past_right,
			   (SELECT coalesce(sum(gold_total), 0) FROM leases p WHERE p.user_id = l.user_id AND p.model = l.model) past_total
			 FROM leases l JOIN users u ON u.id = l.user_id
			 WHERE l.status = 'submitted' ORDER BY l.submitted_at LIMIT 50`,
		).map((r) => ({ ...r, work: JSON.parse(r.work) as Work[] }));
	}

	submission(leaseId: string): { kind: Kind; key: string; work: Work[] } {
		const l = this.one<{ kind: Kind; r2_key: string; work: string }>(
			"SELECT kind, r2_key, work FROM leases WHERE id = ? AND r2_key IS NOT NULL", leaseId);
		return l ? { kind: l.kind, key: l.r2_key, work: JSON.parse(l.work) } : fail(404, "no such submission");
	}

	/** `redo` lists tasks within an accepted lease that still need another reader. */
	verdict(leaseId: string, v: { accept: boolean; reason?: string; redo?: string[]; gold_right?: number; gold_total?: number },
		prep: { reel: string; typed: FrameRef[]; hand: FrameRef[] } | null): void {
		this.ctx.storage.transactionSync(() => {
			const l = this.one<{ user_id: string; kind: Kind; status: string }>(
				"SELECT user_id, kind, status FROM leases WHERE id = ?", leaseId);
			if (!l) return fail(404, "no such lease");
			if (l.status !== "submitted") fail(409, `already ${l.status}`);
			this.sql.exec(
				"UPDATE leases SET status = ?, reason = ?, gold_right = ?, gold_total = ? WHERE id = ?",
				v.accept ? "accepted" : "rejected", v.reason ?? null, v.gold_right ?? null, v.gold_total ?? null, leaseId);
			if (!v.accept) return this.free(leaseId);
			for (const task of v.redo ?? []) {
				const gone = this.sql.exec("DELETE FROM claims WHERE task_id = ? AND lease_id = ?", task, leaseId);
				if (gone.rowsWritten) this.sql.exec("UPDATE tasks SET open_slots = open_slots + 1 WHERE id = ?", task);
			}
			this.sql.exec("UPDATE claims SET state = 'accepted' WHERE lease_id = ?", leaseId);
			// The new reading takes the place of the same model family's old one, see again().
			this.sql.exec(`DELETE FROM claims WHERE state = 'old' AND EXISTS (SELECT 1 FROM claims n WHERE n.lease_id = ?
				AND n.task_id = claims.task_id AND n.user_id = claims.user_id AND n.family = claims.family)`, leaseId);
			if (l.kind === "prep" && prep) {
				this.sql.exec("UPDATE tasks SET status = 'done' WHERE reel = ? AND kind = 'prep'", prep.reel);
				for (const [hand, frames] of [[0, prep.typed], [1, prep.hand]] as const) {
					// Shuffled, so that ordinary groups look just like test groups.
					const f = [...frames];
					for (let i = f.length - 1; i > 0; i--) {
						const j = Math.floor(Math.random() * (i + 1));
						[f[i], f[j]] = [f[j], f[i]];
					}
					for (let i = 0; i < f.length; i += GROUP) {
						const frames = JSON.stringify(f.slice(i, i + GROUP));
						this.sql.exec("INSERT INTO tasks VALUES (?, 'read', ?, ?, 2, 2, 'open', 0, ?, ?, ?)",
							id(), prep.reel, frames, Math.floor(Math.random() * 2 ** 31), hand, frames);
					}
				}
			}
		});
	}

	/**
	 * Read groups with all their readings in, ready to compare. They wait until enough of
	 * their reel is read, or nothing else in it is outstanding.
	 */
	ready() {
		return this.all<{ id: string; reel: string; frames: string; needed: number; leases: string; final: number }>(
			`WITH r AS MATERIALIZED (
			   SELECT t.id, t.reel, t.frames, t.needed, json_group_array(json_object(
			     'lease', c.lease_id, 'user', c.user_id, 'family', c.family, 'handle', u.handle)) leases
			   FROM tasks t JOIN claims c ON c.task_id = t.id AND c.state = 'accepted' JOIN users u ON u.id = c.user_id
			   WHERE t.kind = 'read' AND t.status = 'open' AND t.open_slots = 0
			   GROUP BY t.id HAVING count(*) >= t.needed),
			 reels AS (SELECT reel, count(*) n, sum(json_array_length(frames)) read FROM r GROUP BY reel)
			 SELECT r.*, EXISTS (SELECT 1 FROM finals WHERE finals.reel = r.reel) final FROM r JOIN reels USING (reel)
			 WHERE read + (SELECT count(DISTINCT frame) FROM names WHERE names.reel = r.reel) >= ${NEIGHBOURS}
			   OR n = (SELECT count(*) FROM tasks o WHERE o.reel = r.reel AND o.kind = 'read' AND o.status = 'open')
			 ORDER BY r.reel LIMIT 200`,
		).map((t) => ({
			...t,
			frames: JSON.parse(t.frames) as FrameRef[],
			leases: this.refs(t.leases),
		}));
	}

	/** Settled surnames of a reel, as [frame, surname]. */
	names(reel: string): [number, string][] {
		return this.all<{ frame: number; name: string }>("SELECT frame, name FROM names WHERE reel = ? ORDER BY frame", reel)
			.map((r) => [r.frame, r.name]);
	}

	/** Reels with every group read that have not had their final check, with the groups waiting for a person. */
	finished() {
		const reels = this.all<{ reel: string }>(
			`SELECT reel FROM tasks p WHERE kind = 'prep' AND status = 'done'
			 AND NOT EXISTS (SELECT 1 FROM finals f WHERE f.reel = p.reel)
			 AND NOT EXISTS (SELECT 1 FROM tasks o WHERE o.reel = p.reel AND o.kind = 'read' AND o.status = 'open') LIMIT 3`);
		return reels.map(({ reel }) => ({ reel, groups: this.waiting(reel) }));
	}

	/** Groups of a reel that wait for a person, once the final check can no longer change them. */
	people(reel: string) {
		return this.one("SELECT 1 x FROM finals WHERE reel = ?", reel) ? this.waiting(reel) : [];
	}

	private waiting(reel: string) {
		return this.groups(reel).filter((t) => t.status === "human").map(({ id, frames, leases }) => ({ id, frames, leases }));
	}

	/** Who read a group. `owner` lets two readings of the same person count as two. */
	private refs(leases: string): { lease: string; user: string; family: string; owner: boolean }[] {
		return (JSON.parse(leases) as { lease: string; user: string; family: string; handle: string }[])
			.map(({ handle, ...l }) => ({ ...l, owner: this.owns(handle) }));
	}

	private groups(reel: string) {
		return this.all<{ id: string; status: string; frames: string; crops: string; leases: string }>(
			`SELECT t.id, t.status, t.frames, t.crops, json_group_array(json_object(
			   'lease', c.lease_id, 'user', c.user_id, 'family', c.family, 'handle', u.handle)) leases
			 FROM tasks t JOIN claims c ON c.task_id = t.id AND c.state = 'accepted' JOIN users u ON u.id = c.user_id
			 WHERE t.reel = ? AND t.kind = 'read' GROUP BY t.id`, reel,
		).map((t) => ({ id: t.id, status: t.status, frames: JSON.parse(t.frames) as FrameRef[], crops: JSON.parse(t.crops) as FrameRef[],
			leases: this.refs(t.leases) }));
	}

	/** Those of the given frames that are finished, by group, with the version a person last handed in. */
	closed(reel: string, wanted: number[]) {
		if (!this.one("SELECT 1 x FROM finals WHERE reel = ?", reel)) return [];
		const versions = new Map(this.all<{ frame: number; version: string }>(
			"SELECT frame, version FROM checked WHERE reel = ?", reel).map((r) => [r.frame, r.version]));
		return this.groups(reel).map((t) => {
			const open = t.status === "done" ? [] : t.frames.map((f) => f.frame);
			return { id: t.id, leases: t.leases, frames: t.crops.filter((f) => wanted.includes(f.frame) && !open.includes(f.frame))
				.map((f) => ({ ...f, version: versions.get(f.frame) ?? null })) };
		}).filter((t) => t.frames.length);
	}

	/** Replace the surnames of finished frames after a person corrected them. Returns the frames that are finished. */
	correct(taskId: string, checked: [number, string][], names: [number, string][]): number[] {
		const t = this.one<{ reel: string }>("SELECT reel FROM tasks WHERE id = ? AND kind = 'read'", taskId);
		if (!t) return fail(404, "no such group");
		const frames = this.closed(t.reel, checked.map(([f]) => f)).find((g) => g.id === taskId)?.frames.map((f) => f.frame) ?? [];
		if (frames.length !== checked.length) fail(409, "some of these frames are not finished");
		this.ctx.storage.transactionSync(() => {
			for (const frame of frames) this.sql.exec("DELETE FROM names WHERE reel = ? AND frame = ?", t.reel, frame);
			for (const [frame, name] of names) {
				if (frames.includes(frame)) this.sql.exec("INSERT OR IGNORE INTO names VALUES (?, ?, ?, ?)", t.reel, frame, name, taskId);
			}
			this.remember(t.reel, checked);
		});
		return frames;
	}

	private remember(reel: string, checked: [number, string][]): void {
		for (const [frame, version] of checked) {
			this.sql.exec("INSERT INTO checked VALUES (?, ?, ?) ON CONFLICT (reel, frame) DO UPDATE SET version = excluded.version", reel, frame, version);
		}
	}

	/** End the final check of a reel. Settled frames in `reopen` get one more reading, or a person. */
	finish(reel: string, reopen: number[]): number {
		return this.ctx.storage.transactionSync(() => {
			if (this.one("SELECT 1 x FROM finals WHERE reel = ?", reel)) return 0;
			this.sql.exec("INSERT INTO finals VALUES (?)", reel);
			const byTask = new Map<string, number[]>();
			for (const frame of new Set(reopen)) {
				const n = this.one<{ task: string }>("SELECT task FROM names WHERE reel = ? AND frame = ?", reel, frame);
				if (n) byTask.set(n.task, [...(byTask.get(n.task) ?? []), frame]);
			}
			let count = 0;
			for (const [task, frames] of byTask) {
				const t = this.one<{ status: string; needed: number; frames: string; crops: string }>(
					"SELECT status, needed, frames, crops FROM tasks WHERE id = ?", task)!;
				const again = (JSON.parse(t.crops) as FrameRef[]).filter((f) => frames.includes(f.frame));
				for (const frame of frames) this.sql.exec("DELETE FROM names WHERE reel = ? AND frame = ?", reel, frame);
				count += again.length;
				if (t.status === "human" || t.needed >= MAX_READINGS) {
					const waiting = t.status === "human" ? (JSON.parse(t.frames) as FrameRef[]) : [];
					this.sql.exec("UPDATE tasks SET status = 'human', frames = ? WHERE id = ?", JSON.stringify([...waiting, ...again]), task);
				} else {
					this.sql.exec(`UPDATE tasks SET status = 'open', frames = ?, needed = needed + 1, open_slots = 1, priority = -1
						WHERE id = ?`, JSON.stringify(again), task);
				}
			}
			this.sql.exec("UPDATE counts SET n = n - ? WHERE name = 'frames_agreed'", count);
			return count;
		});
	}

	round(taskId: string): number {
		return this.one<{ needed: number }>("SELECT needed FROM tasks WHERE id = ? AND kind = 'read'", taskId)?.needed
			?? fail(404, "no such group");
	}

	/** Close the agreed frames of a group and ask for one more reading of the open ones. */
	settle(taskId: string, open: number[], names: [number, string][], checked: [number, string][] = []): string {
		const t = this.one<{ reel: string; needed: number; status: string; frames: string }>(
			"SELECT reel, needed, status, frames FROM tasks WHERE id = ? AND kind = 'read'", taskId);
		if (!t) return fail(404, "no such group");
		if (t.status !== "open" && t.status !== "human") return t.status;
		const all = JSON.parse(t.frames) as FrameRef[];
		const left = all.filter((f) => open.includes(f.frame));
		return this.ctx.storage.transactionSync(() => {
			this.remember(t.reel, checked.filter(([frame]) => all.some((f) => f.frame === frame) && !open.includes(frame)));
			this.sql.exec("INSERT INTO counts VALUES ('frames_agreed', ?1) ON CONFLICT (name) DO UPDATE SET n = n + ?1",
				all.length - left.length);
			for (const [frame, name] of names) {
				if (all.some((f) => f.frame === frame) && !open.includes(frame)) {
					this.sql.exec("INSERT OR IGNORE INTO names VALUES (?, ?, ?, ?)", t.reel, frame, name, taskId);
				}
			}
			if (left.length && t.status === "open" && t.needed < MAX_READINGS) {
				this.sql.exec(`UPDATE tasks SET frames = ?, needed = needed + 1, open_slots = open_slots + 1, priority = -1
					WHERE id = ?`, JSON.stringify(left), taskId);
				return "open";
			}
			const status = left.length ? "human" : "done";
			this.sql.exec("UPDATE tasks SET status = ?, frames = ?, open_slots = 0 WHERE id = ?",
				status, JSON.stringify(left.length ? left : all), taskId);
			return status;
		});
	}

	/** Block someone and send everything of theirs that is not settled yet to other readers. */
	block(userId: string): void {
		this.ctx.storage.transactionSync(() => {
			this.sql.exec("UPDATE users SET trust = 'blocked' WHERE id = ?", userId);
			this.sql.exec("DELETE FROM review_seen WHERE user_id = ? AND id IN (SELECT id FROM review WHERE status = 'open')", userId);
			const open = this.all<{ id: string }>(
				`SELECT DISTINCT l.id FROM leases l WHERE l.user_id = ? AND l.kind = 'read'
				 AND l.status IN ('active', 'submitted', 'accepted')`, userId);
			for (const { id: lease } of open) {
				this.sql.exec(
					`UPDATE tasks SET open_slots = open_slots + 1 WHERE status = 'open'
					 AND id IN (SELECT task_id FROM claims WHERE lease_id = ? AND state != 'old')`, lease);
				this.sql.exec(
					`DELETE FROM claims WHERE lease_id = ?
					 AND task_id IN (SELECT id FROM tasks WHERE status = 'open')`, lease);
				this.sql.exec("UPDATE leases SET status = 'rejected', reason = 'account blocked' WHERE id = ? AND status != 'accepted'", lease);
			}
		});
	}

	health(): { judge_seen: number; oldest_waiting: number | null } {
		return {
			judge_seen: this.one<{ n: number }>("SELECT n FROM counts WHERE name = 'judge_seen'")?.n ?? 0,
			oldest_waiting: this.one<{ at: number | null }>("SELECT min(submitted_at) at FROM leases WHERE status = 'submitted'")!.at,
		};
	}

	// --- public numbers -----------------------------------------------------

	stats() {
		this.expire();
		const tasks: Record<string, number> = {};
		for (const r of this.all<{ k: string; n: number }>(
			"SELECT kind || '_' || status k, count(*) n FROM tasks GROUP BY kind, status")) tasks[r.k] = r.n;
		return {
			reels_total: (tasks.prep_open ?? 0) + (tasks.prep_done ?? 0),
			reels_prepared: tasks.prep_done ?? 0,
			groups_open: tasks.read_open ?? 0,
			frames_agreed: this.one<{ n: number }>("SELECT n FROM counts WHERE name = 'frames_agreed'")?.n ?? 0,
			groups_agreed: tasks.read_done ?? 0,
			groups_for_people: tasks.read_human ?? 0,
			frames_waiting: this.one<{ n: number }>(
				"SELECT coalesce(sum(json_array_length(frames)), 0) n FROM tasks WHERE kind = 'read' AND status != 'done'")!.n,
			images_to_review: this.one<{ n: number }>("SELECT count(*) n FROM review WHERE status = 'open'")!.n,
			images_reviewed: this.one<{ n: number }>("SELECT count(*) n FROM review WHERE status = 'done'")!.n,
			working_now: this.one<{ n: number }>("SELECT count(DISTINCT user_id) n FROM leases WHERE status = 'active'")!.n,
			waiting_for_check: this.one<{ n: number }>("SELECT count(*) n FROM leases WHERE status = 'submitted'")!.n,
			// Only accepted work earns credit.
			board: this.all<{ handle: string; groups: number; reels: number; reviewed: number }>(
				`SELECT u.handle, u.reviewed, count(l.id) FILTER (WHERE l.kind = 'read') groups,
				   count(l.id) FILTER (WHERE l.kind = 'prep') reels
				 FROM users u LEFT JOIN claims c ON c.user_id = u.id AND c.state = 'accepted' LEFT JOIN leases l ON l.id = c.lease_id
				 WHERE u.trust NOT IN ('blocked', 'house')
				 GROUP BY u.id HAVING groups + reels + u.reviewed > 0
				 ORDER BY groups + 20 * reels + u.reviewed DESC LIMIT 100`),
		};
	}
}
