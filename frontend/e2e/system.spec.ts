import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import type { Source, SourceStats, SystemOverview } from "../src/lib/apiTypes";
import { settled } from "./settled";
import { serveStatus, VERSION } from "./status";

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
		icon_url: null,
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

const OVERVIEW: SystemOverview = {
	sources: [
		{ id: 1, last_fetch_at: "2026-11-06T08:00:00.000Z", articles: 1250 },
		{ id: 2, last_fetch_at: "2026-11-06T08:05:00.000Z", articles: 1 },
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
) {
	await serveStatus(
		page,
		{
			time_zone: timeZone,
			secret_changed_at: secretChangedAt,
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

test("the System page shows sources, jobs, problems and the version", async ({
	page,
}, testInfo) => {
	await serveSystem(page, OVERVIEW);
	await page.goto("/system");
	const sources = page.getByRole("region", { name: "Sources" });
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
	await expect(failing).toContainText("The feed answered 503");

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
	// No notice: the device uses the same time zone.
	await expect(page.getByRole("region", { name: "Notices" })).toHaveCount(0);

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
		await expect(page.getByRole("region", { name: "Notices" })).toContainText(
			"Feedora uses Europe/Paris, this device America/New_York",
		);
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
