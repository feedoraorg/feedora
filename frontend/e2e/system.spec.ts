import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import type {
	AiUsage,
	Source,
	SourceStats,
	Status,
	SystemOverview,
} from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { settled } from "./settled";
import { DEFAULT_SETTINGS, serveStatus, VERSION } from "./status";

// The app targets WCAG 2.2 AA.
const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

const DAY = 24 * 60 * 60 * 1000;

function source(id: number, title: string, fields: Partial<Source> = {}) {
	return {
		id,
		kind: "rss",
		url: "https://feedora.example.com/feed",
		title,
		feed_title: title,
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
		...fields,
	} satisfies Source;
}

const SOURCES = [
	source(1, "Le Monde"),
	source(2, "Old blog", {
		error_since: new Date(Date.now() - 4 * DAY).toISOString(),
		last_error: "The feed answered 503",
	}),
];

/** This month: text generation priced, chat without prices. */
const USAGE: AiUsage = {
	months: [
		"2026-11",
		"2026-10",
		"2026-09",
		"2026-08",
		"2026-07",
		"2026-06",
	].map((month, n) => ({
		month,
		models: [
			{
				kind: "text",
				calls: n ? 0 : 10,
				tokens_in: n ? 0 : 52_000,
				tokens_out: n ? 0 : 4_100,
				cost: n ? null : 0.52,
				uncosted_calls: 0,
			},
			{
				kind: "chat",
				calls: n ? 0 : 4,
				tokens_in: n ? 0 : 9_000,
				tokens_out: n ? 0 : 1_200,
				cost: null,
				uncosted_calls: n ? 0 : 4,
			},
		],
	})),
};

const OVERVIEW: SystemOverview = {
	sources: [
		{
			id: 1,
			last_fetch_at: "2026-11-06T08:00:00.000Z",
			articles: 1250,
			as_browser: false,
		},
		{
			id: 2,
			last_fetch_at: "2026-11-06T08:05:00.000Z",
			articles: 1,
			as_browser: true,
		},
	],
	loops: [
		{
			name: "fetch",
			last_run: "2026-11-06T08:05:00Z",
			last_error: null,
			failing: false,
			backlog: 0,
		},
		{
			name: "extract",
			last_run: "2026-11-06T07:00:00Z",
			last_error: { at: "2026-11-06T08:00:00Z", error: "OperationalError" },
			failing: true,
			backlog: 12,
		},
	],
	problems: [
		{
			time: "2026-11-06T08:00:00Z",
			level: "ERROR",
			module: "feedora.core.jobs",
			message: "Job pass failed",
			fields: { job: "extract" },
			error: "OperationalError",
		},
		{
			time: "2026-11-06T07:30:00Z",
			level: "WARNING",
			module: "feedora.sources.fetching",
			message: "Fetch failed",
			fields: { source: "2", status: "503" },
			error: null,
		},
	],
	prompts: [],
	embedding_model: {
		name: "Granite Embedding 97M Multilingual R2 (int8)",
		folder: null,
		license:
			"Granite Embedding 97M Multilingual R2 by IBM, in the ONNX export by onnx-community, is licensed under the Apache License, Version 2.0: https://www.apache.org/licenses/LICENSE-2.0",
		vectors: 1234,
	},
	auto_summaries: {
		paused: null,
		limited_until: null,
		sources: 0,
		written: 0,
		skipped: {
			read: 0,
			failed: 0,
			summarized: 0,
			same_story: 0,
			too_short: 0,
		},
	},
	topic_suggestions: { paused: null },
	// 2 h 30 min ago: shown rounded up, "3 hours".
	started_at: new Date(Date.now() - 2.5 * 60 * 60_000).toISOString(),
};

const STATS: SourceStats[] = [
	{
		id: 1,
		arrived: 84,
		hidden: 4,
		opened: 22,
		read_seconds: 6000,
		liked: 3,
		disliked: 1,
		starred: 2,
	},
	{
		id: 2,
		arrived: 0,
		hidden: 0,
		opened: 0,
		read_seconds: 0,
		liked: 0,
		disliked: 0,
		starred: 0,
	},
];

async function serveSystem(
	page: Page,
	overview: SystemOverview,
	timeZone = "UTC",
	secretChangedAt: string | null = null,
	modelChanged = false,
	browser: Status["browser"] = "absent",
) {
	await serveStatus(
		page,
		{
			browser,
			time_zone: timeZone,
			secret_changed_at: secretChangedAt,
			embedding_model_changed: modelChanged,
			jobs: overview.loops.map(({ name, backlog, failing }) => ({
				name,
				backlog,
				failing,
			})),
		},
		SOURCES,
	);
	await page.route("/api/system", (route) => route.fulfill({ json: overview }));
	await page.route("/api/sources/stats", (route) =>
		route.fulfill({ json: STATS }),
	);
	await page.route("/api/database", (route) =>
		route.fulfill({ json: { size: 102_500_000, unused: 3_200_000 } }),
	);
}

test("Settings lists the sources with their fetches; a name opens its details", async ({
	page,
}) => {
	await serveSystem(page, OVERVIEW);
	await page.goto("/settings#sources");
	const sources = page.getByRole("region", { name: "Sources", exact: true });
	await expect(sources.getByRole("listitem").first()).toContainText(
		"Le MondeLast fetch Nov 6, 2026, 8:00 AM · 1,250 articles",
	);
	await expect(sources.getByRole("listitem").first()).toContainText(
		"84 new · 28% opened · 1 h 40 min read in 30 days",
	);
	const failing = sources.getByRole("listitem").nth(1);
	await expect(failing).toContainText("Nothing new in 30 days");
	await expect(failing).toContainText("Can't be fetched");
	await expect(failing).toContainText("1 article");
	// Only the source whose site refuses feed readers says so.
	await expect(failing).toContainText("Read as a browser");
	await expect(page.getByText("Read as a browser")).toHaveCount(1);
	await expect(failing).toContainText("The feed answered 503");
	await expectAccessibleInBothSchemes(page);

	await failing.getByRole("button", { name: "Old blog" }).click();
	// On the Sources page.
	const details = page.getByRole("region", { name: "Source details" });
	await expect(details.getByLabel("Name")).toBeVisible();
	await details
		.getByRole("button", { name: /^(Close the source details|All sources)$/ })
		.locator("visible=true")
		.click();
	await expect(page).toHaveURL("/sources");
});

test("a long source list shows 10, then 50 more with each Show more", async ({
	page,
}) => {
	await serveSystem(page, OVERVIEW);
	const many = Array.from({ length: 63 }, (_, n) =>
		source(n + 1, `Source ${n + 1}`),
	);
	await page.route("/api/sources", (route) => route.fulfill({ json: many }));
	await page.goto("/settings#sources");
	const sources = page.getByRole("region", { name: "Sources", exact: true });
	await expect(sources.getByRole("listitem")).toHaveCount(10);
	const more = sources.getByRole("button", { name: "Show more" });
	await expect(more).toHaveAccessibleDescription("10 of 63");
	await more.click();
	await expect(sources.getByRole("listitem")).toHaveCount(60);
	await expect(more).toHaveAccessibleDescription("60 of 63");
	await more.click();
	await expect(sources.getByRole("listitem")).toHaveCount(63);
	await expect(more).toHaveCount(0);
});

test("the source list keeps its height while its lines load", async ({
	page,
}) => {
	await serveSystem(page, OVERVIEW);
	let answer = () => {};
	const held = new Promise<void>((resolve) => {
		answer = resolve;
	});
	for (const [path, json] of [
		["/api/system", OVERVIEW],
		["/api/sources/stats", STATS],
	] as const) {
		await page.route(path, async (route) => {
			await held;
			await route.fulfill({ json });
		});
	}
	await page.goto("/settings#sources");
	const sources = page.getByRole("region", { name: "Sources", exact: true });
	const first = sources.getByRole("listitem").first();
	await expect(sources.getByRole("listitem")).toHaveCount(SOURCES.length);
	// The rest of the section is there too.
	await expect(page.getByRole("region", { name: "Fetching" })).toBeVisible();
	// Nothing is said of a source before its fetches are known.
	await expect(sources).not.toContainText("Never fetched");
	const before = await first.boundingBox();

	answer();
	await expect(first).toContainText("1,250 articles");
	await expect(first).toContainText("read in 30 days");
	expect((await first.boundingBox())?.height).toBe(before?.height);
});

test("the System page shows jobs, problems, the version and how long it has run", async ({
	page,
}, testInfo) => {
	await serveSystem(page, OVERVIEW);
	await page.goto("/system");
	// The sources are listed in Settings.
	await expect(page.getByRole("region", { name: "Sources" })).toHaveCount(0);

	// As wide as a page's column, and as close to the header as a Settings section.
	if (page.viewportSize()?.width === 1280) {
		const first = page.getByRole("region", { name: "Notices" });
		const box = await first.boundingBox();
		expect(box?.width).toBe(960);
		expect(box?.y).toBe(52 + 16);

		// Centered beside the sidebar on a wider window, as wide.
		await page.setViewportSize({ width: 1920, height: 800 });
		const main = await page.getByRole("main").evaluate((element) => {
			const { left } = element.getBoundingClientRect();
			return { left, right: left + element.clientWidth };
		});
		const wide = await first.boundingBox();
		if (!wide) throw new Error("not laid out");
		expect(wide.width).toBe(960);
		expect(
			Math.abs(wide.x - main.left - (main.right - wide.x - wide.width)),
		).toBeLessThanOrEqual(1);
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	const jobs = page.getByRole("region", { name: "Background jobs" });
	await expect(jobs).toContainText(
		"Fetch sourcesLast run Nov 6, 2026, 8:05 AM",
	);
	const extract = jobs.getByRole("listitem").nth(1);
	await expect(extract).toContainText("Failing");
	await expect(extract).toContainText("12 to do");
	await expect(extract).toContainText(
		"Last error Nov 6, 2026, 8:00 AM: OperationalError",
	);

	const problems = page.getByRole("region", { name: "Recent problems" });
	await expect(problems.getByRole("listitem").first()).toContainText(
		"Job pass failed (OperationalError)",
	);
	await expect(problems.getByRole("listitem").nth(1)).toContainText(
		"source=2 status=503",
	);
	await expect(page.getByText(VERSION, { exact: true })).toBeVisible();
	await expect(page.getByText("Running for")).toBeVisible();
	await expect(page.getByText("3 hours", { exact: true })).toBeVisible();
	// Its groups sit right under the page's title in the outline.
	await expect(
		page.getByRole("heading", { name: "About", level: 2 }),
	).toBeVisible();
	await expect(page.getByRole("heading", { level: 3 })).toHaveCount(0);
	// About: the license, and two plain links that leave Feedora.
	const about = page.getByRole("region", { name: "About" });
	await expect(about).toContainText(
		"Feedora is free. If it is useful to you, you can support its development.",
	);
	await expect(about).toContainText("AGPL-3.0");
	const code = about.getByRole("link", {
		name: "github.com/feedoraorg/feedora",
	});
	await expect(code).toHaveAttribute(
		"href",
		"https://github.com/feedoraorg/feedora",
	);
	await expect(code).toHaveAttribute("target", "_blank");
	await expect(
		about.getByRole("link", { name: "GitHub Sponsors" }),
	).toHaveAttribute("href", "https://github.com/sponsors/feedoraorg");
	// The notices name what fails, the reason for the dot: the job, and the
	// sources that can't be fetched. None for the time zone, the device's.
	const notices = page.getByRole("region", { name: "Notices" });
	await expect(notices).toContainText(
		"Extract article textFailingLast error Nov 6, 2026, 8:00 AM: OperationalError",
	);
	await expect(notices).toContainText("1 source can't be fetched");
	await expect(notices).toContainText("Old blog");
	await expect(
		notices.getByRole("link", { name: "Sources & filters" }),
	).toHaveAttribute("href", "/settings#sources");
	await expect(notices).not.toContainText("Time zone");

	// The phone shows the sidebar in its drawer.
	if (testInfo.project.name === "desktop") {
		await expect(
			page
				.getByRole("link", { name: /System/ })
				.getByRole("img", { name: "Needs attention" }),
		).toBeVisible();
	}
	await settled(page);
	const results = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
	expect(results.violations).toEqual([]);
});

test.describe("on a device in another time zone", () => {
	test.use({ timezoneId: "America/New_York" });

	test("a notice tells, and System shows its dot", async ({
		page,
	}, testInfo) => {
		const working = {
			...OVERVIEW,
			loops: OVERVIEW.loops.map((loop) => ({
				...loop,
				last_error: null,
				failing: false,
			})),
			problems: [],
		};
		await serveSystem(page, working, "Europe/Paris");
		await page.goto("/system");
		const notices = page.getByRole("region", { name: "Notices" });
		await expect(notices).toContainText(
			"Feedora uses Europe/Paris, this device America/New_York",
		);
		// No job fails.
		await expect(notices).not.toContainText("Failing");
		await expect(
			page.getByRole("region", { name: "Recent problems" }),
		).toContainText("No warnings or errors since Feedora started.");
		if (testInfo.project.name === "desktop") {
			await expect(
				page
					.getByRole("link", { name: /System/ })
					.getByRole("img", { name: "Needs attention" }),
			).toBeVisible();
		}
	});
});

test("recent problems show 10, and Show more moves the focus to the first new one", async ({
	page,
}) => {
	const problem = OVERVIEW.problems[0];
	if (!problem) throw new Error("OVERVIEW has a problem");
	await serveSystem(page, {
		...OVERVIEW,
		problems: Array.from({ length: 70 }, (_, n) => ({
			...problem,
			message: `Problem ${n + 1}`,
		})),
	});
	await page.goto("/system");
	const problems = page.getByRole("region", { name: "Recent problems" });
	const rows = problems.getByRole("listitem");
	await expect(rows).toHaveCount(10);
	const more = problems.getByRole("button", { name: "Show more" });
	await expect(more).toHaveAccessibleDescription("10 of 70");
	await more.press("Enter");
	await expect(rows).toHaveCount(60);
	// The button stays, but the reader goes on with the new rows.
	await expect(rows.nth(10)).toBeFocused();
	await expect(rows.nth(10)).toContainText("Problem 11");
	await more.press("Enter");
	await expect(rows).toHaveCount(70);
	// The button went: the focus did not go with it.
	await expect(rows.nth(60)).toBeFocused();
	await expect(more).toHaveCount(0);
});

test("a changed secret key asks for the AI provider keys again", async ({
	page,
}, testInfo) => {
	const working = {
		...OVERVIEW,
		loops: OVERVIEW.loops.map((loop) => ({ ...loop, failing: false })),
	};
	await serveSystem(page, working, "UTC", "2026-11-06T08:00:00Z");
	await page.goto("/system");
	const notices = page.getByRole("region", { name: "Notices" });
	await expect(notices).toContainText("Secret key changed");
	await expect(notices).toContainText(
		"Feedora's secret key changed on Nov 6, 2026, 8:00 AM",
	);
	if (testInfo.project.name === "desktop") {
		await expect(
			page
				.getByRole("link", { name: /System/ })
				.getByRole("img", { name: "Needs attention" }),
		).toBeVisible();
	}
	await settled(page);
	const results = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
	expect(results.violations).toEqual([]);
});

test("the System page names the embedding model, its license and its vectors", async ({
	page,
}) => {
	await serveSystem(page, {
		...OVERVIEW,
		loops: [
			...OVERVIEW.loops.map((loop) => ({ ...loop, failing: false })),
			{
				name: "embed",
				last_run: "2026-11-06T08:05:00Z",
				last_error: null,
				failing: false,
				backlog: 56,
			},
		],
	});
	await page.goto("/system");
	const local = page.getByRole("region", { name: "Local AI" });
	await expect(local).toContainText(
		"Embedding modelGranite Embedding 97M Multilingual R2 (int8)",
	);
	await expect(local).toContainText("1,234 articles · 56 to do");
	await expect(local.locator("[lang=en]")).toContainText(
		"licensed under the Apache License, Version 2.0",
	);
	await expect(
		page.getByRole("region", { name: "Background jobs" }),
	).toContainText("Embed articles");
	await local.scrollIntoViewIfNeeded();
	await expectAccessibleInBothSchemes(page, {
		include: "main",
		screenshot: "system-local-ai",
	});
});

test("another embedding model shows its folder and no license", async ({
	page,
}) => {
	await serveSystem(page, {
		...OVERVIEW,
		embedding_model: {
			name: "Mine",
			folder: "/models/mine",
			license: null,
			vectors: 1,
		},
	});
	await page.goto("/system");
	const local = page.getByRole("region", { name: "Local AI" });
	await expect(local).toContainText(
		"Set by FEEDORA_EMBEDDING_MODEL: /models/mine",
	);
	await expect(local).toContainText("1 article");
	await expect(local.locator("[lang=en]")).toHaveCount(0);
});

test("a changed embedding model asks for reset-embeddings", async ({
	page,
}, testInfo) => {
	const working = {
		...OVERVIEW,
		loops: OVERVIEW.loops.map((loop) => ({ ...loop, failing: false })),
	};
	await serveSystem(page, working, "UTC", null, true);
	await page.goto("/system");
	const notices = page.getByRole("region", { name: "Notices" });
	await expect(notices).toContainText("Embedding model changed");
	await expect(notices).toContainText("then restart Feedora");
	await expect(notices.locator("code")).toHaveText(
		"docker exec -it feedora feedora reset-embeddings",
	);
	if (testInfo.project.name === "desktop") {
		await expect(
			page
				.getByRole("link", { name: /System/ })
				.getByRole("img", { name: "Needs attention" }),
		).toBeVisible();
	}
	await expectAccessibleInBothSchemes(page, {
		include: "main",
		screenshot: "system-model-changed",
	});
});

test("System shows no dot while every job works", async ({ page }) => {
	const working = {
		...OVERVIEW,
		loops: OVERVIEW.loops.map((loop) => ({ ...loop, failing: false })),
	};
	await serveSystem(page, working);
	await page.goto("/system");
	await expect(
		page.getByRole("region", { name: "Background jobs" }),
	).toBeVisible();
	await expect(page.getByRole("img", { name: "Needs attention" })).toHaveCount(
		0,
	);
});

test("Compact database shows the size it leaves", async ({ page }) => {
	await serveStatus(page);
	await page.route("/api/database", (route) =>
		route.fulfill({ json: { size: 102_500_000, unused: 3_200_000 } }),
	);
	let compacted = 0;
	await page.route("/api/database/compact", (route) => {
		compacted += 1;
		return route.fulfill({ json: { size: 99_300_000, unused: 0 } });
	});
	await page.goto("/system");
	const database = page.getByRole("region", { name: "Database" });
	await expect(database).toContainText("102.5 MB, 3.2 MB of it unused.");
	await settled(page);
	const results = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
	expect(results.violations).toEqual([]);

	await database.getByRole("button", { name: "Compact database" }).click();
	await expect(page.getByText("Database compacted: 99.3 MB.")).toBeVisible();
	await expect(database).toContainText("99.3 MB, none of it unused.");
	expect(compacted).toBe(1);
});

test("the System page shows this month's AI usage and the prompt versions", async ({
	page,
}) => {
	await serveSystem(page, {
		...OVERVIEW,
		prompts: [
			{ task: "summary", hash: "3f2a9c1d0b7e" },
			{ task: "discussion_summary", hash: "9b1c4d2e8f0a" },
			{ task: "chat", hash: "a0b1c2d3e4f5" },
		],
	});
	await page.route("/api/ai/usage", (route) => route.fulfill({ json: USAGE }));
	await page.goto("/system");
	const ai = page.getByRole("region", { name: "AI", exact: true });
	await expect(ai).toContainText(
		"AI usage this month14 calls, $0.52, plus 4 calls without a price",
	);
	await expect(ai).toContainText("Summaries3f2a9c1d0b7e");
	await expect(ai).toContainText("Discussion summaries9b1c4d2e8f0a");
	await expect(ai).toContainText("Chata0b1c2d3e4f5");
	await settled(page);
	await expectAccessibleInBothSchemes(page, { screenshot: "system-ai" });
});

test("the System page shows why automatic summaries are paused, with Resume, else what they left out", async ({
	page,
}) => {
	await serveSystem(page, {
		...OVERVIEW,
		auto_summaries: {
			paused: { code: "ai_spending_limit", detail: "Spending limit." },
			limited_until: null,
			sources: 2,
			written: 0,
			skipped: OVERVIEW.auto_summaries.skipped,
		},
	});
	let resumed = 0;
	await page.route("/api/system/auto-summaries/resume", (route) => {
		resumed++;
		return route.fulfill({ status: 204 });
	});
	await page.goto("/system");
	const ai = page.getByRole("region", { name: "AI", exact: true });
	await expect(ai).toContainText(
		"Automatic summaries" +
			"Your AI provider refused: spending limit or credit reached." +
			" They resume once Text generation or its provider changes," +
			" or with Resume.Resume",
	);
	await settled(page);
	await expectAccessibleInBothSchemes(page, {
		screenshot: "system-auto-paused",
	});
	await ai.getByRole("button", { name: "Resume" }).click();
	await expect.poll(() => resumed).toBe(1);

	await serveSystem(page, {
		...OVERVIEW,
		loops: [
			...OVERVIEW.loops,
			{
				name: "auto-summary",
				last_run: "2026-11-06T08:06:00Z",
				last_error: null,
				failing: false,
				backlog: 4,
			},
		],
		auto_summaries: {
			paused: null,
			limited_until: null,
			sources: 3,
			written: 7,
			skipped: {
				read: 12,
				failed: 3,
				summarized: 0,
				same_story: 1,
				too_short: 2,
			},
		},
	});
	await page.reload();
	await expect(ai).toContainText(
		"Written in the last 24 hours: 7. Left out in the last check: 12 read ·" +
			" 3 failed · 1 more from the same story · 2 too short.On for 3 sources",
	);
	await expect(
		page.getByRole("region", { name: "Background jobs" }),
	).toContainText("Write automatic summaries");
	await settled(page);
	await expectAccessibleInBothSchemes(page, {
		screenshot: "system-auto-skipped",
	});

	await serveSystem(page, {
		...OVERVIEW,
		auto_summaries: {
			...OVERVIEW.auto_summaries,
			sources: 1,
			limited_until: "2026-11-06T09:30:00Z",
		},
	});
	await page.route("/api/settings", (route) =>
		route.fulfill({
			json: { ...DEFAULT_SETTINGS, automatic_summaries_per_day: 10 },
		}),
	);
	await page.reload();
	await expect(ai).toContainText(
		"They write up to 10 summaries a day. The next one comes after Nov 6, 2026",
	);
	const limited = ai.getByText("Daily limit reached", { exact: true });
	await expect(limited).toBeVisible();
	await expect(limited).not.toHaveClass(/bad/);
	await settled(page);
	await expectAccessibleInBothSchemes(page, {
		screenshot: "system-auto-limited",
	});
});

test("the System page says how to turn automatic summaries on when no source has them", async ({
	page,
}) => {
	// Still paused from before the last source was turned off.
	await serveSystem(page, {
		...OVERVIEW,
		auto_summaries: {
			paused: { code: "ai_spending_limit", detail: "Spending limit." },
			limited_until: null,
			sources: 0,
			written: 0,
			skipped: { ...OVERVIEW.auto_summaries.skipped, read: 3 },
		},
	});
	await page.goto("/system");
	const ai = page.getByRole("region", { name: "AI", exact: true });
	await expect(ai).toContainText(
		"Automatic summariesTurn them on for a source in its details." +
			"OffSuggest new topics automaticallyOffPrompt versions",
	);
	await expect(ai.getByRole("button", { name: "Resume" })).toHaveCount(0);
});

test("the System page shows why automatic topic suggestions are paused", async ({
	page,
}) => {
	await serveSystem(page, {
		...OVERVIEW,
		loops: [
			...OVERVIEW.loops,
			{
				name: "topic-suggest",
				last_run: "2026-11-06T08:06:00Z",
				last_error: null,
				failing: false,
				backlog: 0,
			},
		],
		topic_suggestions: {
			paused: { code: "ai_bad_key", detail: "Bad key." },
		},
	});
	await page.route("/api/settings", (route) =>
		route.fulfill({
			json: { ...DEFAULT_SETTINGS, topic_suggestions_auto: true },
		}),
	);
	await page.goto("/system");
	const ai = page.getByRole("region", { name: "AI", exact: true });
	await expect(ai).toContainText(
		"Suggest new topics automatically" +
			"Your AI provider refused the API key." +
			" It resumes once Text generation or its provider changes," +
			" or once you switch it off and on.Paused",
	);
	await expect(ai.getByText("Paused", { exact: true })).toHaveClass(/bad/);
	await expect(
		page.getByRole("region", { name: "Background jobs" }),
	).toContainText("Suggest new topics");
	await settled(page);
	await expectAccessibleInBothSchemes(page, {
		screenshot: "system-topics-paused",
	});
});

test("the System page says when this month's AI usage can't load", async ({
	page,
}) => {
	await serveSystem(page, OVERVIEW);
	await page.route("/api/ai/usage", (route) =>
		route.fulfill({
			status: 500,
			contentType: "application/problem+json",
			json: { code: "internal_error", detail: "Internal error" },
		}),
	);
	await page.goto("/system");
	await expect(
		page.getByRole("region", { name: "AI", exact: true }),
	).toContainText(
		"AI usage this monthCouldn't load the usage: Feedora failed to handle this. Try again.",
		// After the query's 3 retries, about 7 seconds.
		{ timeout: 15_000 },
	);
});

test("the signed-in browser shows once it answers, with a notice when it stops", async ({
	page,
}) => {
	const working = {
		...OVERVIEW,
		loops: OVERVIEW.loops.map((loop) => ({ ...loop, failing: false })),
	};
	await serveSystem(page, working);
	await page.goto("/system");
	await expect(page.getByText("Running for")).toBeVisible();
	await expect(page.getByText("Signed-in browser")).toHaveCount(0);

	await page.unrouteAll();
	await serveSystem(page, working, "UTC", null, false, "ready");
	await page.reload();
	await expect(page.getByText("Signed-in browser")).toBeVisible();
	await expect(page.getByText("Ready", { exact: true })).toBeVisible();
	// Its sign-ins are in Settings.
	await expect(
		page.getByRole("main").getByRole("link", { name: "Settings", exact: true }),
	).toHaveAttribute("href", "/settings#browser");
	await expect(page.getByRole("region", { name: "Notices" })).not.toContainText(
		"Signed-in browser",
	);

	await page.unrouteAll();
	await serveSystem(page, working, "UTC", null, false, "unreachable");
	await page.reload();
	const notices = page.getByRole("region", { name: "Notices" });
	await expect(notices).toContainText("Signed-in browser not reachable");
	await expect(notices).toContainText("docker compose ps");
	await expect(page.getByText("Not reachable", { exact: true })).toBeVisible();
	await expectAccessibleInBothSchemes(page, {
		include: "main",
		screenshot: "system-browser-unreachable",
	});
	// A sign-in holds the browser: it answers, so it is no problem.
	await page.unrouteAll();
	await serveSystem(page, working, "UTC", null, false, "signing_in");
	await page.reload();
	await expect(page.getByText("Signing in", { exact: true })).toBeVisible();
	await expect(page.getByText("Not reachable", { exact: true })).toHaveCount(0);
	await expect(page.getByRole("region", { name: "Notices" })).not.toContainText(
		"Signed-in browser",
	);
});
