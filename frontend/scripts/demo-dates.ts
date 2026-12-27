// SPDX-License-Identifier: AGPL-3.0-only

/// <reference types="node" />
// Moves the demo database's dates (architecture §4, Demo), so that its newest
// article arrived `now`: every time and day in every table moves by the same
// amount, which keeps Today, Trending and "2 hours ago" true on the day the
// demo is recorded. Run it on a copy, before Feedora starts on it:
//
//   node scripts/demo-dates.ts <feedora.db> [now]
import { DatabaseSync } from "node:sqlite";
import { fileURLToPath } from "node:url";

// How Feedora writes times and days (core/db.py `db_time`), as GLOB patterns.
const D = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]";
const TIME = `${D}T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]Z`;

/** Moves every time and day of `db` so that the newest article's first
    sighting is `now`; returns the seconds moved. */
export function moveDates(db: DatabaseSync, now: Date): number {
	const newest = db
		.prepare("SELECT max(first_seen_at) AS at FROM items")
		.get() as { at: string | null };
	if (!newest.at) throw new Error("the database has no articles");
	const seconds = Math.round((now.getTime() - Date.parse(newest.at)) / 1000);
	// Days move by whole days, so that a day stays the day of its times.
	const days = Math.round(seconds / 86_400);
	const tables = db
		.prepare(
			"SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT LIKE 'sqlite_%' AND sql NOT LIKE 'CREATE VIRTUAL%'",
		)
		.all() as { name: string }[];
	db.exec("BEGIN");
	for (const { name } of tables) {
		// FTS5 keeps its own tables beside the virtual one.
		if (/_(data|idx|docsize|config|content)$/.test(name)) continue;
		const columns = db
			.prepare(`SELECT name, type FROM pragma_table_info(?)`)
			.all(name) as { name: string; type: string }[];
		for (const column of columns) {
			if (column.type && column.type.toUpperCase() !== "TEXT") continue;
			const c = `"${column.name}"`;
			db.exec(
				`UPDATE "${name}" SET ${c} = strftime('%Y-%m-%dT%H:%M:%SZ', ${c}, '${seconds >= 0 ? "+" : ""}${seconds} seconds') WHERE ${c} GLOB '${TIME}'`,
			);
			db.exec(
				`UPDATE "${name}" SET ${c} = date(${c}, '${days >= 0 ? "+" : ""}${days} days') WHERE ${c} GLOB '${D}'`,
			);
		}
	}
	db.exec("COMMIT");
	return seconds;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
	const [file, at] = process.argv.slice(2);
	if (!file)
		throw new Error("usage: node scripts/demo-dates.ts <feedora.db> [now]");
	const now = at ? new Date(at) : new Date();
	const db = new DatabaseSync(file);
	const seconds = moveDates(db, now);
	db.close();
	console.log(`moved ${(seconds / 86_400).toFixed(1)} days`);
}
