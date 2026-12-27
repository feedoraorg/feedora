// SPDX-License-Identifier: AGPL-3.0-only

import { DatabaseSync } from "node:sqlite";
import { expect, test } from "vitest";
import { moveDates } from "./demo-dates";

test("every time and day moves so that the newest article arrived now", () => {
	const db = new DatabaseSync(":memory:");
	db.exec(`
		CREATE TABLE items (id INTEGER PRIMARY KEY, first_seen_at TEXT NOT NULL, published_at TEXT, title TEXT);
		CREATE TABLE usage (day TEXT, cost REAL, note TEXT);
		INSERT INTO items VALUES (1, '2026-12-20T10:00:00Z', '2026-12-19T23:30:00Z', '2026-12-20T10:00:00Z is a title');
		INSERT INTO items VALUES (2, '2026-12-18T08:00:00Z', NULL, 'Older');
		INSERT INTO usage VALUES ('2026-12-20', 0.5, 'kept');
	`);
	const seconds = moveDates(db, new Date("2027-03-12T10:00:00Z"));
	expect(seconds).toBe(82 * 86_400);
	expect(
		db
			.prepare(
				"SELECT first_seen_at, published_at, title FROM items ORDER BY id",
			)
			.all(),
	).toEqual([
		{
			first_seen_at: "2027-03-12T10:00:00Z",
			published_at: "2027-03-11T23:30:00Z",
			title: "2026-12-20T10:00:00Z is a title",
		},
		{
			first_seen_at: "2027-03-10T08:00:00Z",
			published_at: null,
			title: "Older",
		},
	]);
	expect(db.prepare("SELECT day, cost, note FROM usage").get()).toEqual({
		day: "2027-03-12",
		cost: 0.5,
		note: "kept",
	});
});

test("a database without articles is refused", () => {
	const db = new DatabaseSync(":memory:");
	db.exec(
		"CREATE TABLE items (id INTEGER PRIMARY KEY, first_seen_at TEXT NOT NULL)",
	);
	expect(() => moveDates(db, new Date())).toThrow("no articles");
});
