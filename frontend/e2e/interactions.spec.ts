// SPDX-License-Identifier: AGPL-3.0-only

import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import {
	expect as baseExpect,
	type Locator,
	type Page,
	test,
} from "@playwright/test";
import type { Item, ItemRow, Source } from "../src/lib/apiTypes";
import { serveStatus } from "./status";
import { drag } from "./touch";
import { switchAway } from "./visibility";

// Lab interaction check (architecture §14): with the CPU 4× slower, as
// Lighthouse's mobile preset has it, the slowest interaction of each flow
// (its INP, read with web-vitals) stays within Google's "good" limit.
const CPU_SLOWDOWN = 4;
const INP_LIMIT = 200;

// Under the slowdown a slow runner can take longer than the default 5 s to
// render a long article. The waits only find out when the page is ready; the
// INP limit is what is checked.
const expect = baseExpect.configure({ timeout: 15_000 });
test.describe.configure({ timeout: 90_000 });

// web-vitals' standalone build, which declares `webVitals`, then a call that
// keeps the INP in `window.inp`. One script: Playwright runs each init script
// in a function of its own. Every interaction counts: web-vitals ignores the
// ones under 40 ms by default, and the browser reports none under 16 ms.
const MEASURE_INP = `${readFileSync(
	join(
		createRequire(import.meta.url).resolve("web-vitals"),
		"../web-vitals.iife.js",
	),
	"utf8",
)}
webVitals.onINP((metric) => { window.inp = metric.value; }, {
	reportAllChanges: true,
	durationThreshold: 16,
});`;

declare global {
	interface Window {
		inp?: number;
	}
}

const SOURCES: Source[] = [
	{
		id: 1,
		kind: "rss",
		url: "https://feedora.example.com/feed",
		title: "Le Monde",
		feed_title: "Le Monde",
		custom_title: null,
		text_from: "page",
		status: "active",
		unread: 0,
		error_since: null,
		last_error: null,
		last_new_at: null,
		fetched: true,
		icon_url: null,
		rules: null,
		text_choice: true,
		category_id: null,
		in_stream: true,
		auto_summaries: false,
		turned_off: false,
		login_refused: false,
	},
];

// A long list: ten pages of 50, as after scrolling far down the stream.
const ROW_COUNT = 500;

const SENTENCE =
	"Le noyau consomme moins d'énergie en veille, et le nouveau pilote réduit la latence des disques sans changer la configuration. ";

// A long article, about 9,000 words: sections of paragraphs, lists, quotes
// and code blocks, for the Markdown renderer and the reader's layout.
const LONG_TEXT = Array.from(
	{ length: 40 },
	(_, section) => `## Section ${section + 1}

${Array.from({ length: 5 }, () => SENTENCE.repeat(8)).join("\n\n")}

- Un *premier* point, avec [un lien](https://feedora.example.com/${section})
- Un **deuxième** point, avec du \`code\`
- Un troisième point

> ${SENTENCE}

\`\`\`sh
uname -r
journalctl --boot --priority=warning
\`\`\`
`,
).join("\n");

function item(id: number): Item {
	return {
		id,
		title: `Article ${id}`,
		url: `https://feedora.example.com/${id}`,
		author: null,
		published_at: "2026-11-03T09:30:00Z",
		first_seen_at: "2026-11-03T09:45:00Z",
		listed_at: "2026-11-03T09:30:00Z",
		sources: [
			{ id: 1, title: "Le Monde", comments_url: null, comments_site: null },
		],
		text: LONG_TEXT,
		content_from: "page",
		text_removed: false,
		page_blocked: null,
		has_feed_text: false,
		own_text: false,
		media: null,
		lang: "fr",
		expected_seconds: 2700,
		read: false,
		starred: false,
		picked: false,
		feedback: null,
		summary: null,
		has_discussion: false,
		discussion_summary: null,
		translations: [],
		story: [],
		topics: [],
		highlights: [],
	};
}

function row(id: number): ItemRow {
	return {
		id,
		title: `Article ${id}`,
		url: `https://feedora.example.com/${id}`,
		sources: [{ id: 1, title: "Le Monde" }],
		published_at: null,
		first_seen_at: new Date(Date.now() - id * 60_000).toISOString(),
		listed_at: new Date(Date.now() - id * 60_000).toISOString(),
		read: false,
		starred: false,
		picked: false,
		label: null,
		story_others: 0,
		picture: null,
	};
}

/** Serves the long list, each article with the long text, and accepts state
    changes. Starts measuring INP when the page loads. */
async function serveLongList(page: Page) {
	const rows = Array.from({ length: ROW_COUNT }, (_, i) => row(i + 1));
	await serveStatus(
		page,
		{
			unread: {
				stream: ROW_COUNT,
				today: 0,
				sources: [{ id: 1, count: ROW_COUNT }],
				saved: [],
				topics: [],
				categories: [],
				trends: [],
			},
		},
		SOURCES,
		{ items: rows, next_cursor: null, newest: "newest-1" },
	);
	await page.route(/\/api\/items\/\d+(\/state)?$/, (route) => {
		const request = route.request();
		const id = Number(/\/items\/(\d+)/.exec(request.url())?.[1]);
		if (request.method() === "PUT") {
			const { read_via, ...change } = request.postDataJSON();
			return route.fulfill({
				json: { read: false, starred: false, feedback: null, ...change },
			});
		}
		return route.fulfill({ json: item(id) });
	});
	await page.addInitScript({ content: MEASURE_INP });
}

/** Slows the CPU down from here on, once the page has loaded and done what
    it does when idle (loading the code that comes on demand), so that the
    checks time the interactions, not the loading. */
async function throttle(page: Page) {
	await page.evaluate(
		() => new Promise((resolve) => requestIdleCallback(resolve)),
	);
	await page.waitForLoadState("networkidle");
	const cdp = await page.context().newCDPSession(page);
	await cdp.send("Emulation.setCPUThrottlingRate", { rate: CPU_SLOWDOWN });
}

/** Waits until the frame after the last input has been presented, when the
    browser has measured the interaction. */
async function nextFrame(page: Page) {
	await page.evaluate(
		() =>
			new Promise((resolve) =>
				requestAnimationFrame(() => requestAnimationFrame(resolve)),
			),
	);
}

// The interactions are plain input events, each followed by a wait for the
// next frame, before anything else: Playwright finds elements by role with
// code in the page, which walks the long page and would add its time to the
// interaction's.

/** Clicks the middle of `target`, or taps it on a touch screen. */
async function press(page: Page, target: Locator) {
	const box = await target.boundingBox();
	if (!box) throw new Error("not visible");
	const x = box.x + box.width / 2;
	const y = box.y + box.height / 2;
	if (test.info().project.use.hasTouch) await page.touchscreen.tap(x, y);
	else await page.mouse.click(x, y);
	await nextFrame(page);
}

async function pressKey(page: Page, key: string) {
	await page.keyboard.press(key);
	await nextFrame(page);
}

/** The page's INP so far, in milliseconds. web-vitals takes interactions in
    when idle or when the page is hidden, so this hides the page. */
async function inp(page: Page): Promise<number> {
	await switchAway(page);
	const value = await page.evaluate(() => window.inp);
	// The first interaction is always reported (its first-input entry), so a
	// missing value means the measurement is broken, not that it was fast.
	if (value === undefined) throw new Error("web-vitals reported no INP");
	console.log(
		`${test.info().title} (${test.info().project.name}): ${value} ms`,
	);
	return value;
}

function list(page: Page) {
	return page.getByRole("region", { name: "Articles" });
}

function reader(page: Page) {
	return page.getByRole("region", { name: "Article", exact: true });
}

function rowLink(page: Page, id: number) {
	return list(page).getByRole("link", { name: new RegExp(`Article ${id} `) });
}

async function expectOpen(page: Page, id: number) {
	await expect(
		reader(page).getByRole("heading", { name: `Article ${id}`, exact: true }),
	).toBeVisible();
	await expect(
		reader(page).getByRole("heading", { name: "Section 40" }),
	).toBeAttached();
}

test("the check measures a slow interaction", async ({ page }) => {
	await serveLongList(page);
	await page.goto("/");
	await expect(rowLink(page, 1)).toBeVisible();
	// The slowdown applies: a fixed piece of work takes about 4 times longer.
	const work = () =>
		page.evaluate(() => {
			const start = performance.now();
			let sum = 0;
			for (let i = 0; i < 5_000_000; i++) sum += Math.sqrt(i);
			return performance.now() - start + sum * 0;
		});
	// The fastest of a few runs: a single one can be slowed by anything else
	// on the machine, which would shrink the measured ratio.
	const fastest = async () => {
		const times = [];
		for (let run = 0; run < 3; run++) times.push(await work());
		return Math.min(...times);
	};
	await work(); // Once first, so that both timings run compiled code.
	const before = await fastest();
	await throttle(page);
	expect(await fastest()).toBeGreaterThan(2.5 * before);
	// A click the page takes 300 ms to answer, at the slowed-down speed too,
	// on a plain element of the test's own: the app's controls may stop a
	// click before it reaches the window.
	await page.evaluate(() => {
		const target = document.createElement("div");
		target.id = "slow";
		target.style.cssText =
			"position: fixed; inset: 0 auto auto 0; z-index: 9999; inline-size: 40px; block-size: 40px";
		document.body.append(target);
		addEventListener("click", () => {
			const end = performance.now() + 300;
			while (performance.now() < end);
		});
	});
	await press(page, page.locator("#slow"));
	expect(await inp(page)).toBeGreaterThanOrEqual(300);
});

test("opening a long article responds fast", async ({ page }) => {
	await serveLongList(page);
	await page.goto("/");
	await expect(rowLink(page, 1)).toBeVisible();
	await throttle(page);
	await press(page, rowLink(page, 1));
	await expectOpen(page, 1);
	expect(await inp(page)).toBeLessThanOrEqual(INP_LIMIT);
});

test("marking an article read in a long list responds fast", async ({
	page,
	isMobile,
}) => {
	await serveLongList(page);
	if (isMobile) {
		// A swipe on a row, the phone's way.
		await page.goto("/");
		const link = rowLink(page, 3);
		await expect(link).toHaveAccessibleName(/^Unread /);
		await throttle(page);
		await drag(page, link, 200);
		await nextFrame(page);
		await expect(link).not.toHaveAccessibleName(/^Unread /);
	} else {
		// m on the open article, which opening marked read: unread, then read.
		await page.goto("/item/3");
		await expectOpen(page, 3);
		const link = rowLink(page, 3);
		await expect(link).not.toHaveAccessibleName(/^Unread /);
		await throttle(page);
		await pressKey(page, "m");
		await expect(link).toHaveAccessibleName(/^Unread /);
		await pressKey(page, "m");
		await expect(link).not.toHaveAccessibleName(/^Unread /);
	}
	expect(await inp(page)).toBeLessThanOrEqual(INP_LIMIT);
});

test("j and k between long articles respond fast", async ({ page }) => {
	await serveLongList(page);
	await page.goto("/item/1");
	await expectOpen(page, 1);
	await throttle(page);
	for (const [key, id] of [
		["j", 2],
		["j", 3],
		["j", 4],
		["k", 3],
		["k", 2],
	] as const) {
		await pressKey(page, key);
		await expectOpen(page, id);
	}
	expect(await inp(page)).toBeLessThanOrEqual(INP_LIMIT);
});

test("opening a menu responds fast", async ({ page }) => {
	await serveLongList(page);
	await page.goto("/item/1");
	await expectOpen(page, 1);
	await throttle(page);
	await press(page, reader(page).getByRole("button", { name: "More actions" }));
	await expect(page.getByRole("menu")).toBeVisible();
	expect(await inp(page)).toBeLessThanOrEqual(INP_LIMIT);
});

function sidebar(page: Page) {
	return page.getByRole("navigation", { name: "Sources and views" });
}

test("switching views responds fast", async ({ page, isMobile }) => {
	await serveLongList(page);
	await page.goto("/");
	await expect(rowLink(page, 1)).toBeVisible();
	if (isMobile) {
		// The drawer, opened before the check.
		await page.getByRole("button", { name: "Show sidebar" }).click();
		await expect(sidebar(page)).toBeVisible();
	}
	await throttle(page);
	await press(page, sidebar(page).getByRole("link", { name: /^Le Monde/ }));
	// The pane's heading changes with its list.
	await expect(page.getByRole("heading", { level: 1 })).toHaveText("Le Monde");
	await expect(rowLink(page, 1)).toBeVisible();
	expect(await inp(page)).toBeLessThanOrEqual(INP_LIMIT);
});

test("Unread | All responds fast", async ({ page }) => {
	await serveLongList(page);
	// All lists a read article too, which shows the new list has rendered.
	const rows = Array.from({ length: ROW_COUNT }, (_, i) => row(i + 1));
	await page.route(
		(url) => url.pathname === "/api/items",
		(route) => {
			const all = !new URL(route.request().url()).searchParams.has("unread");
			const items = all ? [{ ...row(0), read: true }, ...rows] : rows;
			return route.fulfill({
				json: { items, next_cursor: null, newest: "newest-1" },
			});
		},
	);
	await page.goto("/");
	await expect(rowLink(page, 1)).toBeVisible();
	await throttle(page);
	await press(page, page.getByRole("radio", { name: "All" }));
	await expect(page.getByRole("radio", { name: "All" })).toBeChecked();
	await expect(rowLink(page, 0)).toBeVisible();
	expect(await inp(page)).toBeLessThanOrEqual(INP_LIMIT);
});

test("opening the drawer responds fast", async ({ page, isMobile }) => {
	test.skip(!isMobile, "the sidebar is a drawer on narrow screens");
	await serveLongList(page);
	await page.goto("/");
	await expect(rowLink(page, 1)).toBeVisible();
	await throttle(page);
	await press(page, page.getByRole("button", { name: "Show sidebar" }));
	await expect(sidebar(page)).toBeVisible();
	expect(await inp(page)).toBeLessThanOrEqual(INP_LIMIT);
});

test("opening a dialog responds fast", async ({ page }) => {
	await serveLongList(page);
	await page.goto("/");
	await expect(rowLink(page, 1)).toBeVisible();
	await throttle(page);
	await page
		.getByRole("region", { name: "Articles" })
		.getByRole("button", { name: "List actions" })
		.click();
	await press(page, page.getByRole("menuitem", { name: "Mark all as read" }));
	await expect(page.getByRole("alertdialog")).toBeVisible();
	expect(await inp(page)).toBeLessThanOrEqual(INP_LIMIT);
});

test("opening a Select responds fast", async ({ page }) => {
	await serveLongList(page);
	await page.goto("/settings#sources");
	const interval = page.getByRole("button", { name: /Fetch interval/ });
	await expect(interval).toBeVisible();
	await throttle(page);
	await press(page, interval);
	await expect(page.getByRole("listbox")).toBeVisible();
	expect(await inp(page)).toBeLessThanOrEqual(INP_LIMIT);
});
