// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test } from "@playwright/test";
import type { Digest, DigestRow, Episode } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { mediaTitle, pressMedia, recordMediaSession } from "./mediaSession";
import { serveMp3 } from "./mp3";
import { serveStatus } from "./status";

const DIGEST: Digest = {
	id: 5,
	scope: { view: "source", id: 1, name: "Le Monde" },
	lang: "fr",
	model: "gpt-5-mini",
	created_at: "2026-11-20T08:00:00Z",
	articles: 2,
	text: "Une journée dominée par la politique budgétaire.",
	items: [],
	themes: [],
	deep: false,
	stories: [],
	audio_seconds: null,
	unread: 0,
	episodes: [
		{
			number: 1,
			kind: "whole",
			theme: null,
			status: "ready",
			progress: null,
			error: null,
			script: "Bonjour, voici votre synthèse du jour.",
			file: true,
			seconds: 40,
			created_at: "2026-11-20T09:00:00Z",
		},
	],
};

const OTHER: Digest = {
	...DIGEST,
	id: 6,
	scope: { view: "stream", id: null, name: "" },
};

function row({ id, scope, lang, model, created_at, articles }: Digest) {
	return { id, scope, lang, model, created_at, articles } as DigestRow;
}

async function serve(page: Page) {
	await serveStatus(page, { time_zone: "Europe/Paris" });
	for (const digest of [DIGEST, OTHER]) {
		await page.route(`/api/digests/${digest.id}`, (route) =>
			route.fulfill({ json: digest }),
		);
		await page.route(`/api/digests/${digest.id}/episodes/1/audio`, serveMp3);
	}
	await page.route("/api/digests", (route) =>
		route.fulfill({ json: [row(DIGEST), row(OTHER)] }),
	);
}

function position(page: Page, id = 5) {
	return page.evaluate(
		(id) => Number(localStorage.getItem(`feedora.player.digest.${id}`)),
		id,
	);
}

/** The digests' page, in the app: the phone's back button, else the
    sidebar's link. */
async function toDigests(page: Page) {
	const back = page.getByRole("button", { name: "All digests" });
	if (await back.isVisible()) await back.click();
	else await page.getByRole("link", { name: "Digests", exact: true }).click();
	await expect(page).toHaveURL("/digests");
}

test("an audio digest plays in the bar, across pages, from where it was left", async ({
	page,
}) => {
	await serve(page);
	await page.goto("/digests/5");
	await page
		.getByRole("region", { name: "Audio digest" })
		.getByRole("button", { name: "Play" })
		.click();
	const player = page.getByRole("region", { name: "Player" });
	await expect(player.getByRole("button", { name: "Pause" })).toBeVisible();
	await expect(player.getByRole("link")).toHaveText("Le Monde");
	const seek = player.getByRole("slider", { name: "Position" });
	await expect(seek).toHaveAttribute("aria-valuetext", /of 0:40$/);

	// The skips show how far they jump: touch screens have no tooltips.
	for (const name of ["Back 15 seconds", "Forward 15 seconds"])
		await expect(
			player.getByRole("button", { name }).locator("svg text"),
		).toHaveText("15");
	await player.getByRole("button", { name: "Forward 15 seconds" }).click();
	await expect
		.poll(async () => Number(await seek.inputValue()))
		.toBeGreaterThanOrEqual(15);

	// It keeps playing in another view.
	await toDigests(page);
	await expect(player.getByRole("button", { name: "Pause" })).toBeVisible();
	await expectAccessibleInBothSchemes(page, { screenshot: "player" });

	await player.getByRole("button", { name: "Pause" }).click();
	expect(await position(page)).toBeGreaterThanOrEqual(15);
	await player.getByRole("button", { name: "Close the player" }).click();
	await expect(player).toHaveCount(0);

	// Played again, it goes on from there.
	await page.goto("/digests/5");
	await page
		.getByRole("region", { name: "Audio digest" })
		.getByRole("button", { name: "Play" })
		.click();
	await expect
		.poll(async () => Number(await player.getByRole("slider").inputValue()))
		.toBeGreaterThanOrEqual(15);
});

test("the lock screen plays, pauses and seeks the audio digest", async ({
	page,
}) => {
	await recordMediaSession(page);
	await serve(page);
	await page.goto("/digests/5");
	await page
		.getByRole("region", { name: "Audio digest" })
		.getByRole("button", { name: "Play" })
		.click();
	const player = page.getByRole("region", { name: "Player" });
	await expect(player.getByRole("button", { name: "Pause" })).toBeVisible();
	expect(await mediaTitle(page)).toBe("Le Monde");

	await pressMedia(page, "pause");
	await expect(
		player.getByRole("button", { name: "Play", exact: true }),
	).toBeVisible();
	const seek = player.getByRole("slider", { name: "Position" });
	await pressMedia(page, "seekto", { seekTime: 20 });
	await expect.poll(async () => Number(await seek.inputValue())).toBe(20);
	await pressMedia(page, "seekbackward");
	await expect.poll(async () => Number(await seek.inputValue())).toBe(5);
	await pressMedia(page, "play");
	await expect(player.getByRole("button", { name: "Pause" })).toBeVisible();

	await player.getByRole("button", { name: "Close the player" }).click();
	expect(await mediaTitle(page)).toBeNull();
	expect(await page.evaluate(() => window.mediaHandlers.play)).toBeNull();
});

test("the speed is set by tenths from 0.5 to 2× and kept on the device", async ({
	page,
}) => {
	await serve(page);
	await page.goto("/digests/5");
	await page
		.getByRole("region", { name: "Audio digest" })
		.getByRole("button", { name: "Play" })
		.click();
	const player = page.getByRole("region", { name: "Player" });
	await player.getByRole("button", { name: "Speed: 1×" }).click();
	const speed = page.getByRole("dialog", { name: "Speed" });
	const slider = speed.getByRole("slider", { name: "Speed" });
	await speed.getByRole("button", { name: "Faster" }).click();
	await expect(speed.getByRole("status")).toHaveText("1.1×");
	await slider.fill("0.5");
	// At the end, Slower stays, doing nothing, so focus stays on it.
	await speed.getByRole("button", { name: "Slower" }).click();
	await expect(speed.getByRole("status")).toHaveText("0.5×");
	await expect(speed.getByRole("button", { name: "Slower" })).toBeFocused();
	await slider.fill("1.4");
	await speed.getByRole("button", { name: "Faster" }).click();
	await expectAccessibleInBothSchemes(page, { screenshot: "speed" });
	await page.keyboard.press("Escape");
	await expect(
		player.getByRole("button", { name: "Speed: 1.5×" }),
	).toBeVisible();
	expect(
		await page.evaluate(() => localStorage.getItem("feedora.player.rate")),
	).toBe("1.5");
});

test("another digest replaces the playing one, each keeping its position", async ({
	page,
}) => {
	await serve(page);
	await page.addInitScript(() =>
		localStorage.setItem("feedora.player.digest.6", "20"),
	);
	await page.goto("/digests/5");
	const play = page
		.getByRole("region", { name: "Audio digest" })
		.getByRole("button", { name: "Play" });
	await play.click();
	const player = page.getByRole("region", { name: "Player" });
	await player.getByRole("button", { name: "Forward 15 seconds" }).click();
	const seek = player.getByRole("slider", { name: "Position" });
	await expect
		.poll(async () => Number(await seek.inputValue()))
		.toBeGreaterThanOrEqual(15);

	await toDigests(page);
	await page
		.getByRole("region", { name: "Digests" })
		.getByRole("link", { name: /Stream \(all sources\)/ })
		.click();
	await play.click();
	await expect(player.getByRole("link")).toHaveText("Stream (all sources)");
	// Digest 6 goes on from its 20 s; digest 5 kept its own.
	await expect
		.poll(async () => Number(await seek.inputValue()))
		.toBeGreaterThanOrEqual(20);
	expect(await position(page, 5)).toBeGreaterThanOrEqual(15);

	// Closed, the focus goes back to Play.
	await player.getByRole("button", { name: "Close the player" }).click();
	await expect(player).toHaveCount(0);
	await expect(play).toBeFocused();
});

test("deleting a playing digest closes the bar and forgets its position", async ({
	page,
}) => {
	await serve(page);
	await page.route("/api/digests/5", (route) =>
		route.request().method() === "DELETE"
			? route.fulfill({ status: 204 })
			: route.fulfill({ json: DIGEST }),
	);
	await page.goto("/digests/5");
	await page
		.getByRole("region", { name: "Audio digest" })
		.getByRole("button", { name: "Play" })
		.click();
	const player = page.getByRole("region", { name: "Player" });
	await player.getByRole("button", { name: "Forward 15 seconds" }).click();
	await player.getByRole("button", { name: "Pause" }).click();
	expect(await position(page)).toBeGreaterThanOrEqual(15);

	await page.getByRole("button", { name: "More actions" }).click();
	await page.getByRole("menuitem", { name: "Delete" }).click();
	await page
		.getByRole("alertdialog", { name: "Delete this digest?" })
		.getByRole("button", { name: "Delete" })
		.click();
	await expect(page).toHaveURL("/digests");
	// A new digest may take its id: it mustn't start where this one was.
	await expect(player).toHaveCount(0);
	expect(await position(page)).toBe(0);
});

test("Play all plays a themed digest's made episodes in order", async ({
	page,
}) => {
	await recordMediaSession(page);
	await serve(page);
	const made = DIGEST.episodes[0] as Episode;
	const themed: Digest = {
		...DIGEST,
		themes: [
			{ number: 1, name: "Budget", items: [] },
			{ number: 2, name: "Climat", items: [] },
		],
		episodes: [
			{ ...made, number: 1, kind: "overview" },
			{ ...made, number: 2, kind: "theme", theme: 1 },
			{
				...made,
				number: 3,
				kind: "theme",
				theme: 2,
				status: null,
				file: false,
			},
		],
	};
	await page.route("/api/digests/5", (route) =>
		route.fulfill({ json: themed }),
	);
	await page.route(/\/api\/digests\/5\/episodes\/\d\/audio$/, serveMp3);
	await page.goto("/digests/5");
	const card = page.getByRole("region", { name: "Audio digest" });
	// One row each, Play on the made ones.
	await expect(
		card.getByRole("button", { name: /^Play (Overview|Budget|Climat)$/ }),
	).toHaveCount(2);
	await card.getByRole("button", { name: "Play all" }).click();
	const player = page.getByRole("region", { name: "Player" });
	const title = player.getByRole("link");
	await expect(title).toHaveText("Le Monde · Overview");
	expect(await mediaTitle(page)).toBe("Le Monde · Overview");
	const previous = player.getByRole("button", { name: "Previous episode" });
	const next = player.getByRole("button", { name: "Next episode" });
	await expect(previous).toBeDisabled();

	// The next starts when one ends; Climat isn't made, so Budget is last.
	await pressMedia(page, "seekto", { seekTime: 39.9 });
	await expect(title).toHaveText("Le Monde · Budget");
	await expect(player.getByRole("button", { name: "Pause" })).toBeVisible();
	await expect(next).toBeDisabled();
	await previous.click();
	await expect(title).toHaveText("Le Monde · Overview");
	await pressMedia(page, "nexttrack");
	await expect(title).toHaveText("Le Monde · Budget");
	expect(await page.evaluate(() => window.mediaHandlers.nexttrack)).toBeNull();
	await expectAccessibleInBothSchemes(page);
});

test("a file that failed plays once pressed again", async ({ page }) => {
	await serve(page);
	const file = "/api/digests/5/episodes/1/audio";
	await page.route(file, (route) => route.abort());
	await page.goto("/digests/5");
	await page.evaluate(() =>
		localStorage.setItem("feedora.player.digest.5", "20"),
	);
	await page
		.getByRole("region", { name: "Audio digest" })
		.getByRole("button", { name: "Play" })
		.click();
	const player = page.getByRole("region", { name: "Player" });
	await expect(player.getByText("Couldn't play it.")).toBeVisible();
	const again = player.getByRole("button", { name: "Play", exact: true });
	await expect(again).toBeVisible();

	// The connection is back.
	await page.route(file, serveMp3);
	await again.click();
	await expect(player.getByRole("button", { name: "Pause" })).toBeVisible();
	await expect(player.getByText("Couldn't play it.")).toHaveCount(0);
	await expect
		.poll(async () => Number(await player.getByRole("slider").inputValue()))
		.toBeGreaterThanOrEqual(20);
});

test("a Play the browser refuses says so, until one plays", async ({
	page,
}) => {
	await page.addInitScript(() => {
		const play = HTMLMediaElement.prototype.play;
		HTMLMediaElement.prototype.play = () =>
			Promise.reject(new DOMException("refused", "NotAllowedError"));
		Object.assign(window, {
			allowPlay: () => {
				HTMLMediaElement.prototype.play = play;
			},
		});
	});
	await serve(page);
	await page.goto("/digests/5");
	await page
		.getByRole("region", { name: "Audio digest" })
		.getByRole("button", { name: "Play" })
		.click();
	const player = page.getByRole("region", { name: "Player" });
	await expect(player.getByText("Couldn't play it.")).toBeVisible();

	await page.evaluate(() =>
		(window as unknown as { allowPlay: () => void }).allowPlay(),
	);
	await player.getByRole("button", { name: "Play", exact: true }).click();
	await expect(player.getByRole("button", { name: "Pause" })).toBeVisible();
	await expect(player.getByText("Couldn't play it.")).toHaveCount(0);
});

test("a digest doesn't start where one that failed was left", async ({
	page,
}) => {
	await serve(page);
	await page.route("/api/digests/5/episodes/1/audio", (route) => route.abort());
	await page.goto("/digests/5");
	await page.evaluate(() =>
		localStorage.setItem("feedora.player.digest.5", "30"),
	);
	const play = page
		.getByRole("region", { name: "Audio digest" })
		.getByRole("button", { name: "Play" });
	await play.click();
	const player = page.getByRole("region", { name: "Player" });
	await expect(player.getByText("Couldn't play it.")).toBeVisible();
	await toDigests(page);
	await page
		.getByRole("link", { name: /Stream/ })
		.last()
		.click();
	await expect(page).toHaveURL("/digests/6");
	await play.click();
	const seek = player.getByRole("slider");
	await expect(seek).toHaveAttribute("aria-valuetext", /of 0:40$/);
	expect(Number(await seek.inputValue())).toBeLessThan(20);
});
