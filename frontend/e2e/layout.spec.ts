// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Locator, type Page, test } from "@playwright/test";
import type { Source } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { settled } from "./settled";
import { serveStatus } from "./status";

const DAY = 24 * 60 * 60 * 1000;

function source(id: number, title: string, fields: Partial<Source> = {}) {
	return {
		id,
		kind: "rss",
		url: `https://feedora.example.com/${id}/feed`,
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
		login_refused: false,
		...fields,
	} satisfies Source;
}

const SOURCES = [
	source(1, "Hacker News: Best", { kind: "hn" }),
	source(2, "Le Monde"),
	source(3, "Old blog", { status: "gone" }),
	source(4, "Quiet weekly", { status: "paused" }),
	source(5, "Security", {
		error_since: new Date(Date.now() - 4 * DAY).toISOString(),
		last_error: "Connection refused",
	}),
];

async function open(page: Page, path = "/") {
	await serveStatus(
		page,
		{
			unread: {
				stream: 12,
				today: 4,
				sources: [
					{ id: 1, count: 7 },
					{ id: 2, count: 5 },
				],
				saved: [],
				topics: [],
				categories: [],
				trends: [],
			},
			starred: 3,
			unread_digests: 2,
		},
		SOURCES,
	);
	await page.goto(path);
	await expect(page.getByRole("main")).toBeVisible();
}

function sidebar(page: Page) {
	return page.getByRole("navigation", { name: "Sources and views" });
}

// The three layouts of architecture §14: three panes, list and reader with a
// drawer, and one pane at a time.
const WIDTHS = { desktop: 1280, tablet: 1000, phone: 412 };

for (const [layout, width] of Object.entries(WIDTHS)) {
	test(`the ${layout} layout has no accessibility violations`, async ({
		page,
		isMobile,
	}) => {
		// A layout is checked on its device: a desktop has a mouse, a tablet and
		// a phone a touch screen.
		test.skip(isMobile === (layout === "desktop"), "checked on its device");
		await page.setViewportSize({ width, height: 800 });
		await open(page);
		await expectAccessibleInBothSchemes(page);
		// The other state: the drawer open, or the pane collapsed.
		if (layout === "desktop") {
			await page.keyboard.press("b");
			await expect(sidebar(page)).toBeHidden();
		} else {
			await expect(sidebar(page)).toBeHidden();
			await page.getByRole("button", { name: "Show sidebar" }).click();
			await expect(sidebar(page)).toBeVisible();
		}
		await expectAccessibleInBothSchemes(page);
	});
}

test("the sidebar shows the counts and the sources' states", async ({
	page,
}) => {
	await page.setViewportSize({ width: WIDTHS.desktop, height: 800 });
	await open(page);
	const nav = sidebar(page);
	const links = nav.getByRole("link");
	await expect(links).toHaveText([
		"Stream12",
		"Today4",
		"Trending",
		"Starred3",
		"Digests2",
		"Hacker News: Best7",
		"Le Monde5",
		"Old blog",
		"Quiet weekly",
		"Security",
		"Settings",
		"System",
	]);
	await expect(nav.getByRole("link", { name: "Stream" })).toHaveAttribute(
		"aria-current",
		"page",
	);
	await expect(
		nav.getByRole("link", { name: "Old blog Feed gone" }),
	).toBeVisible();
	await expect(
		nav.getByRole("link", { name: "Quiet weekly Paused" }),
	).toBeVisible();
	await expect(
		nav.getByRole("link", { name: "Security Can't be fetched" }),
	).toBeVisible();
	await expect(page).toHaveTitle("(12) Stream · Feedora");
});

test("the sidebar grows with a wide window, from 240 to 320 px", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "a wide window");
	const main = page.getByRole("main");
	await open(page);
	for (const [width, sidebarWidth] of [
		[1280, 240],
		[1600, 240],
		[1920, 288],
		[2560, 320],
	] as const) {
		await page.setViewportSize({ width, height: 800 });
		await expect
			.poll(async () => (await main.boundingBox())?.x)
			.toBe(sidebarWidth);
	}
});

test("the sidebar starts with the logo: the app's icon and its name", async ({
	page,
}) => {
	await page.setViewportSize({ width: WIDTHS.desktop, height: 800 });
	await open(page);
	const name = sidebar(page).getByText("Feedora", { exact: true });
	await expect(name).toHaveCSS("font-size", "18px");
	await expect(name).toHaveCSS("font-weight", "700");
	const icon = name.locator("img");
	await expect(icon).toHaveAttribute("src", "/favicon.svg");
	await expect(icon).toHaveAttribute("alt", "");
	// Loaded, at 24 px.
	await expect
		.poll(() => icon.evaluate((img: HTMLImageElement) => img.naturalWidth))
		.toBeGreaterThan(0);
	const box = await icon.boundingBox();
	expect(box?.width).toBe(24);
	expect(box?.height).toBe(24);
});

test("the sidebar shows each site's icon, or its kind's", async ({ page }) => {
	await page.setViewportSize({ width: WIDTHS.desktop, height: 800 });
	// A 1x1 PNG for Le Monde; Security's icon is missing (the 404 of
	// serveStatus), as after a failed fetch.
	const png = Buffer.from(
		"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
		"base64",
	);
	await serveStatus(
		page,
		{},
		SOURCES.map((s) =>
			s.id === 2 || s.id === 5
				? { ...s, icon_url: `/api/sources/${s.id}/icon?v=1` }
				: s,
		),
	);
	await page.route(
		(url) => url.pathname === "/api/sources/2/icon",
		(route) => route.fulfill({ contentType: "image/png", body: png }),
	);
	await page.goto("/");
	const nav = sidebar(page);
	const icon = (name: string) =>
		nav.getByRole("link", { name }).locator("img, svg").first();
	await expect(icon("Le Monde")).toHaveAttribute(
		"src",
		"/api/sources/2/icon?v=1",
	);
	await expect
		.poll(() =>
			icon("Le Monde").evaluate((img: HTMLImageElement) => img.naturalWidth),
		)
		.toBe(1);
	// The kind's icon: no site icon yet (HN's too), or one that failed to load.
	for (const name of ["Old blog", "Security", "Hacker News: Best"]) {
		await expect(icon(name)).toHaveJSProperty("tagName", "svg");
	}
});

test("a long source name ends in an ellipsis, its full name on hover", async ({
	page,
}) => {
	const name = "Le Monde.fr - Actualités et Infos en France et dans le monde";
	await serveStatus(
		page,
		{
			unread: {
				stream: 873,
				today: 0,
				sources: [{ id: 1, count: 873 }],
				saved: [],
				topics: [],
				categories: [],
				trends: [],
			},
		},
		[source(1, name, { status: "paused" })],
	);
	// The pane on a wide screen, and the drawer on a phone.
	for (const width of [WIDTHS.desktop, WIDTHS.phone]) {
		await page.setViewportSize({ width, height: 800 });
		await page.goto("/");
		if (width < 1024) {
			await page.getByRole("button", { name: "Show sidebar" }).click();
			await settled(page);
		}
		const link = sidebar(page).getByRole("link", { name: /Le Monde/ });
		await expect(link).toHaveAccessibleName(`${name} Paused 873`);
		await expect(link.getByText(name)).toHaveAttribute("title", name);
		// The sidebar doesn't scroll sideways, and the count stays in view.
		const count = link.getByText("873");
		expect(
			await count.evaluate((el) => {
				const nav = el.closest("nav") as HTMLElement;
				const right = nav.getBoundingClientRect().right;
				return {
					overflow: nav.scrollWidth - nav.clientWidth,
					countInView: el.getBoundingClientRect().right <= right,
				};
			}),
		).toEqual({ overflow: 0, countInView: true });
	}
});

test("with many sources, the footer stays in view and the current row shows", async ({
	page,
	isMobile,
}) => {
	const many = Array.from({ length: 60 }, (_, n) =>
		source(n + 1, `Source ${String(n + 1).padStart(2, "0")}`),
	);
	await serveStatus(page, {}, many);
	// A reload on a source far down the list.
	await page.goto("/source/55");
	await expect(page.getByRole("main")).toBeVisible();
	if (isMobile) {
		await page.getByRole("button", { name: "Show sidebar" }).click();
	}
	const nav = sidebar(page);
	await expect(nav.getByRole("link", { name: "Source 55" })).toBeInViewport({
		ratio: 1,
	});
	await expect(
		nav.getByRole("link", { name: "Source 01" }),
	).not.toBeInViewport();
	// Settings and System stay reachable, and the lists scroll above them.
	await expect(nav.getByRole("link", { name: "Settings" })).toBeInViewport({
		ratio: 1,
	});
	await expect(nav.getByRole("link", { name: "System" })).toBeInViewport({
		ratio: 1,
	});
	// The buttons that add are in the heading rows, not after the last row.
	await nav.getByRole("link", { name: "Stream" }).scrollIntoViewIfNeeded();
	await expect(nav.getByRole("button", { name: "New topic" })).toBeInViewport();
	await expect(
		nav.getByRole("button", { name: "Add source" }),
	).toBeInViewport();
	await expect(nav.getByRole("link", { name: "Settings" })).toBeInViewport({
		ratio: 1,
	});
});

test("a sidebar heading folds its section, remembered, with its unread total", async ({
	page,
}) => {
	await page.setViewportSize({ width: WIDTHS.desktop, height: 800 });
	await open(page);
	const nav = sidebar(page);
	const heading = nav.getByRole("button", { name: /^Sources/ });
	await expect(heading).toHaveAttribute("aria-expanded", "true");
	// Its rows are a group that the heading names and controls.
	const rows = nav.getByRole("group", { name: "Sources", exact: true });
	await expect(rows.getByRole("link", { name: "Le Monde" })).toBeVisible();
	const id = (await rows.getAttribute("id")) ?? "";
	await expect(heading).toHaveAttribute("aria-controls", id);
	// From the keyboard too, the focus staying on the heading.
	await heading.focus();
	await page.keyboard.press("Enter");
	await expect(heading).toHaveAttribute("aria-expanded", "false");
	await page.keyboard.press("Space");
	await expect(heading).toHaveAttribute("aria-expanded", "true");
	await expect(heading).toBeFocused();
	await heading.click();
	// Folded, the heading counts what its rows did: 7 and 5 unread.
	await expect(heading).toHaveAttribute("aria-expanded", "false");
	await expect(heading).toHaveText("Sources12");
	await expect(nav.getByRole("link", { name: "Le Monde" })).toHaveCount(0);
	// The folded group takes no room among the sidebar's sections.
	await expect(page.locator(`[id="${id}"]`)).toHaveCSS("display", "none");
	// Its buttons stay.
	await expect(nav.getByRole("button", { name: "Add source" })).toBeVisible();
	await expectAccessibleInBothSchemes(page);

	await page.reload();
	await expect(heading).toHaveAttribute("aria-expanded", "false");

	// A source's view opens the section for its row, until the heading is
	// pressed; another view folds it again.
	await page.goto("/source/2");
	await expect(nav.getByRole("link", { name: "Le Monde" })).toHaveAttribute(
		"aria-current",
		"page",
	);
	await heading.click();
	await expect(nav.getByRole("link", { name: "Le Monde" })).toHaveCount(0);
	await heading.click();
	await expect(nav.getByRole("link", { name: "Le Monde" })).toBeVisible();
	await page.reload();
	await expect(heading).toHaveAttribute("aria-expanded", "true");
});

test("a sidebar link opens its view without reloading", async ({ page }) => {
	await page.setViewportSize({ width: WIDTHS.desktop, height: 800 });
	await open(page);
	let loads = 0;
	page.on("load", () => loads++);
	await sidebar(page).getByRole("link", { name: "Le Monde" }).click();
	await expect(page).toHaveURL("/source/2");
	await expect(page).toHaveTitle("(5) Le Monde · Feedora");
	await expect(page.getByRole("heading", { level: 1 })).toHaveText("Le Monde");
	await sidebar(page).getByRole("link", { name: "Starred" }).click();
	await expect(page).toHaveTitle("Starred · Feedora");
	expect(loads).toBe(0);
});

test("a view far down Back's way opens, past the entries the browser dropped", async ({
	page,
}) => {
	await page.setViewportSize({ width: WIDTHS.desktop, height: 800 });
	await open(page);
	await sidebar(page).getByRole("link", { name: "Starred" }).click();
	await expect(page).toHaveTitle("Starred · Feedora");
	// 60 pages opened from Starred by links, each an entry over it (as
	// navigate() pushes them). Browsers keep 50 entries, dropping the oldest:
	// going back to Stream's would never land, and every later link did
	// nothing.
	await page.evaluate(() => {
		for (let i = 0; i < 60; i++)
			history.pushState({ ...history.state, n: history.state.n + 1 }, "");
	});
	await sidebar(page).getByRole("link", { name: "Stream" }).click();
	await expect(page).toHaveURL("/");
	await sidebar(page).getByRole("link", { name: "Le Monde" }).click();
	await expect(page).toHaveURL("/source/2");
	// Back retraces what the browser kept.
	await page.goBack();
	await expect(page).toHaveURL("/");
});

test("a view opened again from further back shows no view on the way", async ({
	page,
}) => {
	await page.setViewportSize({ width: WIDTHS.desktop, height: 800 });
	await open(page);
	for (const [name, title] of [
		["Today", "(4) Today · Feedora"],
		["Starred", "Starred · Feedora"],
		["Le Monde", "(5) Le Monde · Feedora"],
	] as const) {
		await sidebar(page).getByRole("link", { name }).click();
		await expect(page).toHaveTitle(title);
	}
	// Starred moves to the top of Back's way: the app goes back to Today's
	// entry, under it, and pushes from there. Today must not show meanwhile.
	await page.evaluate(() => {
		const seen: string[] = [];
		Object.assign(window, { titlesSeen: seen });
		new MutationObserver(() => seen.push(document.title)).observe(
			document.head,
			{ subtree: true, childList: true, characterData: true },
		);
	});
	await sidebar(page).getByRole("link", { name: "Starred" }).click();
	await expect(page).toHaveTitle("Starred · Feedora");
	await expect(page).toHaveURL("/starred");
	expect(
		await page.evaluate(
			() => (window as unknown as { titlesSeen: string[] }).titlesSeen,
		),
	).toEqual(["Starred · Feedora"]);
	// Back still retraces the views opened, each once.
	await page.goBack();
	await expect(page).toHaveURL("/source/2");
	await page.goBack();
	await expect(page).toHaveURL("/today");
});

test("the search box opens the search view", async ({ page }) => {
	await page.setViewportSize({ width: WIDTHS.desktop, height: 800 });
	await open(page);
	const search = page.getByRole("searchbox", { name: "Search articles" });
	await search.fill("  rust async ");
	await search.press("Enter");
	// The space after the last word tells that it is whole, not a prefix.
	await expect(page).toHaveURL("/search?q=rust+async+");
	await expect(page).toHaveTitle("“rust async” · Feedora");
	await expect(search).toBeFocused();
	// What was typed stays as typed.
	await expect(search).toHaveValue("  rust async ");
});

test("b collapses and restores the sidebar on a wide screen", async ({
	page,
}) => {
	await page.setViewportSize({ width: WIDTHS.desktop, height: 800 });
	await open(page);
	const list = page.getByRole("region", { name: "Articles" });
	const before = await list.boundingBox();
	await page.keyboard.press("b");
	await expect(sidebar(page)).toBeHidden();
	// The panes take the freed width.
	expect((await list.boundingBox())?.x).toBe(0);
	await page.keyboard.press("b");
	await expect(sidebar(page)).toBeVisible();
	expect(await list.boundingBox()).toEqual(before);

	// Typing in the search box is not a shortcut.
	await page.getByRole("searchbox").pressSequentially("b");
	await expect(sidebar(page)).toBeVisible();
	await page.getByRole("button", { name: "Hide sidebar" }).click();
	await expect(sidebar(page)).toBeHidden();

	// Focus in the collapsing pane moves to the button that brings it back.
	await page.getByRole("button", { name: "Show sidebar" }).click();
	await sidebar(page).getByRole("link", { name: "Starred" }).focus();
	await page.keyboard.press("b");
	await expect(
		page.getByRole("button", { name: "Show sidebar" }),
	).toBeFocused();
});

test("a hidden sidebar stays hidden after a reload", async ({ page }) => {
	await page.setViewportSize({ width: WIDTHS.desktop, height: 800 });
	await open(page);
	await page.keyboard.press("b");
	await expect(sidebar(page)).toBeHidden();
	await page.reload();
	await expect(page.getByRole("main")).toBeVisible();
	await expect(sidebar(page)).toBeHidden();
	// / shows it again for its search box, and it stays shown.
	await page.keyboard.press("/");
	await expect(page.getByRole("searchbox")).toBeFocused();
	await page.reload();
	await expect(sidebar(page)).toBeVisible();
});

test("the first Tab stop skips the sidebar to the page's content", async ({
	page,
}) => {
	await page.setViewportSize({ width: WIDTHS.desktop, height: 800 });
	await open(page);
	const skip = page.getByRole("button", { name: "Skip to the content" });
	// Shown only while it has the focus.
	await expect(skip).toHaveCSS("opacity", "0");
	await page.keyboard.press("Tab");
	await expect(skip).toBeFocused();
	await expect(skip).toHaveCSS("opacity", "1");
	await expectAccessibleInBothSchemes(page);
	await page.keyboard.press("Enter");
	await expect(page.getByRole("heading", { name: "Stream" })).toBeFocused();
	// No article is open.
	await expect(
		page.getByRole("button", { name: "Skip to the article" }),
	).toHaveCount(0);
});

test("the address of a view that no longer exists has a title, which Skip to the content reaches", async ({
	page,
}) => {
	await serveStatus(page);
	await page.route(
		(url) => url.pathname === "/api/items",
		(route) =>
			route.fulfill({
				status: 404,
				contentType: "application/problem+json",
				json: { code: "not_found", detail: "Not found" },
			}),
	);
	for (const path of ["/source/99", "/topic/99", "/saved/99", "/trending/99"]) {
		await page.goto(path);
		await expect(page).toHaveTitle("Page not found · Feedora");
		await expect(page.getByText("This no longer exists.")).toBeVisible();
		await expect(
			page.getByRole("link", { name: "Go to Stream" }),
		).toHaveAttribute("href", "/");
	}
	await page.getByRole("button", { name: "Skip to the content" }).focus();
	await page.keyboard.press("Enter");
	await expect(
		page.getByRole("heading", { level: 1, name: "Page not found" }),
	).toBeFocused();
});

test("a view picked in the drawer opens once the drawer is gone", async ({
	page,
}) => {
	// Android Chrome's Back gesture shows a picture of the page an entry
	// left: the drawer must not be in it.
	await page.addInitScript(() => {
		const seen: boolean[] = [];
		Object.assign(window, { drawerAtNavigation: seen });
		const note = () =>
			seen.push(
				document.querySelector(
					'[aria-label="Sources and views"][role=dialog]',
				) !== null,
			);
		for (const name of ["pushState", "replaceState"] as const) {
			const original = history[name].bind(history);
			history[name] = (...args: Parameters<History["pushState"]>) => {
				if (args[2] !== undefined) note();
				original(...args);
			};
		}
	});
	await page.setViewportSize({ width: WIDTHS.tablet, height: 800 });
	await open(page);
	const drawer = page.getByRole("dialog", { name: "Sources and views" });
	for (const [name, url] of [
		["Starred", "/starred"],
		["Settings", "/settings"],
	] as const) {
		await page.getByRole("button", { name: "Show sidebar" }).click();
		await expect(drawer).toBeVisible();
		await drawer.getByRole("link", { name }).click();
		await expect(page).toHaveURL(url);
	}
	expect(
		await page.evaluate(
			() =>
				(window as unknown as { drawerAtNavigation: boolean[] })
					.drawerAtNavigation,
		),
	).toEqual([false, false]);
});

test("below 1024 px the sidebar is a drawer that closes on navigation", async ({
	page,
}) => {
	await page.setViewportSize({ width: WIDTHS.tablet, height: 800 });
	await open(page);
	await expect(sidebar(page)).toBeHidden();
	await page.keyboard.press("b");
	const drawer = page.getByRole("dialog", { name: "Sources and views" });
	await expect(drawer).toBeVisible();
	await page.keyboard.press("Escape");
	await expect(drawer).toBeHidden();
	await page.getByRole("button", { name: "Show sidebar" }).click();
	await expect(drawer).toBeVisible();
	await page.keyboard.press("Escape");
	await expect(
		page.getByRole("button", { name: "Show sidebar" }),
	).toBeFocused();

	await page.getByRole("button", { name: "Show sidebar" }).click();
	await drawer.getByRole("link", { name: "Settings" }).click();
	await expect(page).toHaveURL("/settings");
	await expect(drawer).toBeHidden();
	await expect(page.getByRole("heading", { level: 1 })).toHaveText("Settings");

	// Back closes it, and only it; the next Back leaves the page.
	await page.getByRole("button", { name: "Show sidebar" }).click();
	await expect(drawer).toBeVisible();
	await page.goBack();
	await expect(drawer).toBeHidden();
	await expect(page).toHaveURL("/settings");
	await page.goBack();
	await expect(page).toHaveURL("/");
	await expect(drawer).toBeHidden();
});

test("the sidebar is a pane from 1024 px, the room it and a tablet's content take", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "a wide window");
	await page.setViewportSize({ width: 1024, height: 800 });
	await open(page);
	await expect(sidebar(page)).toBeVisible();
	const main = page.getByRole("main");
	await expect.poll(async () => (await main.boundingBox())?.x).toBe(240);
	await page.setViewportSize({ width: 1023, height: 800 });
	await expect(sidebar(page)).toBeHidden();
	await expect(
		page.getByRole("button", { name: "Show sidebar" }),
	).toBeVisible();
});

test("list and reader share the width with room for both, one shows at a time below", async ({
	page,
}) => {
	const list = page.getByRole("region", { name: "Articles" });
	const reader = page.getByRole("region", { name: "Article", exact: true });
	await page.setViewportSize({ width: WIDTHS.desktop, height: 800 });
	await open(page, "/item/5");
	await expect(list).toBeVisible();
	await expect(reader).toBeVisible();

	await page.setViewportSize({ width: WIDTHS.tablet, height: 800 });
	await expect(list).toBeHidden();
	await expect(reader).toBeVisible();

	await page.setViewportSize({ width: WIDTHS.phone, height: 800 });
	await expect(list).toBeHidden();
	await expect(reader).toBeVisible();
	await page.goto("/");
	await expect(list).toBeVisible();
	await expect(reader).toBeHidden();
});

// index.html draws the page behind a phone's system bars, so Android's
// navigation bar shows the page's background; content stays clear of them.
test("the panes and the drawer stay clear of a phone's system bars", async ({
	page,
}) => {
	const [top, bottom, height] = [24, 40, 800];
	await page.setViewportSize({ width: WIDTHS.phone, height });
	const cdp = await page.context().newCDPSession(page);
	await cdp.send("Emulation.setSafeAreaInsetsOverride", {
		insets: { top, bottom },
	});
	await open(page);
	const within = async (box: { y: number; height: number } | null) => {
		expect(box?.y).toBeGreaterThanOrEqual(top);
		expect((box?.y ?? 0) + (box?.height ?? 0)).toBeLessThanOrEqual(
			height - bottom,
		);
	};
	await within(
		await page.getByRole("region", { name: "Articles" }).boundingBox(),
	);

	await page.getByRole("button", { name: "Show sidebar" }).click();
	const drawer = page.getByRole("dialog", { name: "Sources and views" });
	await expect(drawer).toBeVisible();
	await settled(page);
	await within(await drawer.boundingBox());
});

test("on its side, a phone's camera covers no control", async ({ page }) => {
	const [side, width] = [47, 740];
	await page.setViewportSize({ width, height: 360 });
	const cdp = await page.context().newCDPSession(page);
	await cdp.send("Emulation.setSafeAreaInsetsOverride", {
		insets: { left: side, right: side, bottom: 21 },
	});
	await open(page);
	const isClear = async (control: Locator) => {
		const box = await control.boundingBox();
		expect(box?.x).toBeGreaterThanOrEqual(side);
		expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThanOrEqual(width - side);
	};
	await isClear(page.getByRole("button", { name: "Show sidebar" }));
	await isClear(page.getByRole("button", { name: "List actions" }));
	await page.getByRole("button", { name: "Show sidebar" }).click();
	const drawer = page.getByRole("dialog", { name: "Sources and views" });
	await expect(drawer).toBeVisible();
	await settled(page);
	expect((await drawer.boundingBox())?.width).toBe(288);
	for (const link of await drawer.getByRole("link").all()) await isClear(link);
});

test("in Arabic, the drawer slides in from its own side", async ({ page }) => {
	await page.addInitScript(() =>
		Object.defineProperty(navigator, "languages", { value: ["ar"] }),
	);
	await page.setViewportSize({ width: WIDTHS.phone, height: 800 });
	await open(page);
	await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
	await page.locator("header button").first().click();
	const from = await page.evaluate(async () => {
		for (;;) {
			const slide = document
				.getAnimations()
				.find((each) => (each as CSSAnimation).animationName.includes("slide"));
			const target = (slide?.effect as KeyframeEffect | null)?.target;
			if (slide && target) {
				slide.pause();
				slide.currentTime = 0;
				const { x } = target.getBoundingClientRect();
				slide.finish();
				return x;
			}
			await new Promise(requestAnimationFrame);
		}
	});
	expect(from).toBe(WIDTHS.phone);
});

test("settled() waits for an overlay that is about to animate in", async ({
	page,
}) => {
	// On touch screens React Aria shows a modal a few frames after it mounts,
	// so `data-entering` and the animation start after the click returns.
	await page.setViewportSize({ width: 1000, height: 800 });
	await open(page);
	await page.getByRole("button", { name: "Show sidebar" }).click();
	// The drawer opens as a transition, so it can mount after the click returns.
	await expect(
		page.getByRole("dialog", { name: "Sources and views" }),
	).toBeAttached();
	await settled(page);
	expect(
		await page.evaluate(() => ({
			entering: document.querySelectorAll("[data-entering]").length,
			running: document
				.getAnimations()
				.filter((animation) => animation.playState === "running").length,
		})),
	).toEqual({ entering: 0, running: 0 });
});

test("the keyboard's focus stops under the top bar, never behind it", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "the keyboard");
	await page.setViewportSize({ width: 1280, height: 500 });
	await open(page, "/settings#appearance");
	const pane = page.getByRole("main");
	const bar = pane.getByRole("banner").or(pane.locator("header")).first();
	const barEnd = await bar.evaluate((e) => e.getBoundingClientRect().bottom);
	await pane.getByRole("button").last().focus();
	const scrolled = () =>
		bar.evaluate((element) => {
			let pane = element.parentElement;
			while (pane && getComputedStyle(pane).overflowY !== "auto")
				pane = pane.parentElement;
			return pane?.scrollTop ?? 0;
		});
	expect(await scrolled()).toBeGreaterThan(0);
	// Back up, control by control, to the bar's own.
	for (let i = 0; i < 40; i++) {
		await page.keyboard.press("Shift+Tab");
		const { top, isInBar } = await bar.evaluate((element) => ({
			top: document.activeElement?.getBoundingClientRect().top,
			isInBar: element.contains(document.activeElement),
		}));
		if (isInBar) break;
		expect(top).toBeGreaterThanOrEqual(barEnd);
	}
	// A button of the bar, always in view, scrolls nothing.
	await pane.getByRole("button").last().focus();
	const before = await scrolled();
	await bar.getByRole("button").first().focus();
	expect(await scrolled()).toBe(before);
});
