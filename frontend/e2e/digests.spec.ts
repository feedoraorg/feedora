import { expect, type Page, test } from "@playwright/test";
import type {
	AudioEstimate,
	Digest,
	DigestAudio,
	DigestRow,
	Estimate,
	Item,
	Source,
} from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { serveStatus } from "./status";

const SOURCE: Source = {
	id: 1,
	kind: "rss",
	url: "https://feedora.example.com/feed",
	title: "Le Monde",
	feed_title: "Le Monde",
	custom_title: null,
	text_from: "page",
	status: "active",
	unread: 3,
	error_since: null,
	last_error: null,
	last_new_at: null,
	icon_url: null,
};

const ESTIMATE: Estimate = {
	articles: 4,
	stories: 3,
	headlines: 0,
	left_out: 0,
	tokens: 2400,
	cost: 0.0012,
	asks: false,
};

const TEXT = `Une journée dominée par la politique budgétaire.

## Le budget adopté
Le Parlement a voté le budget mardi soir. [Le Monde](feedora:item/11)

## Le climat
La COP a fixé un nouvel objectif. [Le Monde](feedora:item/12)`;

const DIGEST: Digest = {
	id: 5,
	source: { id: 1, title: "Le Monde" },
	days: 1,
	lang: "fr",
	model: "gpt-5-mini",
	created_at: "2026-11-20T08:00:00Z",
	articles: 2,
	text: TEXT,
	items: [11, 12],
	stories: [],
	unread: 2,
	audio_seconds: null,
	audio: {
		status: null,
		progress: null,
		error: null,
		script: null,
		file: false,
		seconds: null,
		created_at: null,
	},
};

const OLDER: DigestRow = {
	id: 4,
	source: null,
	days: 3,
	lang: "fr",
	model: "gpt-5-mini",
	created_at: "2026-11-19T08:00:00Z",
	articles: 9,
	unread: 0,
	audio_seconds: null,
};

function stream(digest: Digest): string {
	const half = Math.floor(digest.text.length / 2);
	const events: [string, unknown][] = [
		["delta", { text: digest.text.slice(0, half) }],
		["delta", { text: digest.text.slice(half) }],
		["done", { tokens_in: 2400, tokens_out: 300, cost: 0.002, digest }],
	];
	return events
		.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`)
		.join("");
}

/** The digests API with one past digest; records what the page sends. */
async function serve(page: Page) {
	await serveStatus(page, { time_zone: "Europe/Paris" }, [SOURCE]);
	const sent: { estimates: string[]; writes: unknown[]; marked: number } = {
		estimates: [],
		writes: [],
		marked: 0,
	};
	let digests: DigestRow[] = [OLDER];
	let digest = DIGEST;
	await page.route("/api/digests", async (route) => {
		if (route.request().method() === "GET")
			return route.fulfill({ json: digests });
		sent.writes.push(route.request().postDataJSON());
		digests = [DIGEST, ...digests];
		await new Promise((r) => setTimeout(r, 300));
		return route.fulfill({
			contentType: "text/event-stream",
			body: stream(DIGEST),
		});
	});
	await page.route(
		(url) => url.pathname === "/api/digests/estimate",
		(route) => {
			sent.estimates.push(new URL(route.request().url()).search);
			return route.fulfill({ json: ESTIMATE });
		},
	);
	await page.route("/api/digests/5", (route) => {
		if (route.request().method() === "DELETE") {
			digests = digests.filter((row) => row.id !== 5);
			return route.fulfill({ status: 204 });
		}
		return route.fulfill({ json: digest });
	});
	await page.route("/api/digests/5/mark-read", (route) => {
		sent.marked += 1;
		digest = { ...digest, unread: 0 };
		return route.fulfill({ json: { ids: [11, 12] } });
	});
	await page.route("/api/digests/5/audio/estimate", (route) =>
		route.fulfill({ json: AUDIO_ESTIMATE }),
	);
	await page.route("/api/items/12", (route) =>
		route.fulfill({ json: article(12) }),
	);
	return sent;
}

function article(id: number): Item {
	return {
		id,
		title: "La COP fixe un nouvel objectif",
		url: `https://feedora.example.com/${id}`,
		author: null,
		published_at: "2026-11-20T07:00:00Z",
		first_seen_at: "2026-11-20T07:10:00Z",
		sources: [
			{ id: 1, title: "Le Monde", comments_url: null, comments_site: null },
		],
		text: "Le texte de l'article.",
		content_from: "page",
		text_removed: false,
		page_blocked: null,
		has_feed_text: false,
		lang: "fr",
		expected_seconds: 60,
		read: false,
		starred: false,
		feedback: null,
		summary: null,
		has_discussion: false,
		discussion_summary: null,
		story: [],
		topics: [],
	};
}

test("a source's digest is written, read, marked read and deleted", async ({
	page,
}) => {
	const sent = await serve(page);
	// From the source's list, with the source picked.
	await page.goto("/source/1");
	const list = page.getByRole("region", { name: "Articles" });
	await expect(list.getByRole("heading", { name: "Le Monde" })).toBeVisible();
	// In the ⋯ menu on a narrow header, else a button of its own.
	const more = list.getByRole("button", { name: "List actions" });
	if (await more.isVisible()) {
		await more.click();
		await page.getByRole("menuitem", { name: "Write digest" }).click();
	} else await list.getByRole("button", { name: "Write digest" }).click();
	await expect(page).toHaveURL("/digests?source=1");
	const form = page.getByRole("region", { name: "Write a digest" });
	await expect(form.getByRole("button", { name: /From/ })).toContainText(
		"Le Monde",
	);
	await expect(form.getByRole("status")).toHaveText(
		"4 unread articles · 3 stories",
	);
	expect(sent.estimates.at(-1)).toBe("?source=1&days=1");
	await expect(
		page.getByRole("region", { name: "Past digests" }).getByRole("link"),
	).toHaveText(["Stream (all sources) · 3 days"]);
	await expectAccessibleInBothSchemes(page, { screenshot: "digests" });

	await form.getByRole("button", { name: /Write digest · ~\$0\.0012/ }).click();
	await expect(page).toHaveURL("/digests/5");
	expect(sent.writes).toEqual([{ source: 1, days: 1, confirmed: false }]);
	const digest = page.getByRole("article", { name: "Le Monde · 1 day" });
	await expect(
		digest.getByRole("heading", { name: "Le budget adopté" }),
	).toBeVisible();
	await expectAccessibleInBothSchemes(page, { screenshot: "digest" });

	// Its links open the article in the app.
	await digest.getByRole("link", { name: "Le Monde" }).nth(1).click();
	await expect(page).toHaveURL("/item/12");
	await expect(
		page.getByRole("heading", { name: "La COP fixe un nouvel objectif" }),
	).toBeVisible();
	await page.goBack();

	// At the top, next to Listen, and again at the end.
	const markRead = digest.getByRole("button", {
		name: "Mark these 2 articles as read",
	});
	await expect(markRead).toHaveCount(2);
	await markRead.last().click();
	await expect(page.getByText("Marked 2 articles as read")).toBeVisible();
	// The pressed button is gone; the focus moves on to Delete.
	await expect(digest.getByRole("button", { name: "Delete" })).toBeFocused();
	expect(sent.marked).toBe(1);
	await expect(digest.getByRole("button", { name: /Mark these/ })).toHaveCount(
		0,
	);

	await digest.getByRole("button", { name: "Delete" }).click();
	const dialog = page.getByRole("alertdialog", { name: "Delete this digest?" });
	await dialog.getByRole("button", { name: "Delete" }).click();
	// Back where it was written from.
	await expect(page).toHaveURL("/digests?source=1");
	const past = page.getByRole("region", { name: "Past digests" });
	await expect(past.getByRole("link")).toHaveText([
		"Stream (all sources) · 3 days",
	]);
});

test("Mark these as read at the top keeps the focus there", async ({
	page,
}) => {
	const sent = await serve(page);
	await page.goto("/digests/5");
	const digest = page.getByRole("article", { name: "Le Monde · 1 day" });
	await digest
		.getByRole("button", { name: "Mark these 2 articles as read" })
		.first()
		.click();
	await expect(page.getByText("Marked 2 articles as read")).toBeVisible();
	expect(sent.marked).toBe(1);
	await expect(digest.getByRole("button", { name: /Mark these/ })).toHaveCount(
		0,
	);
	// Listen, beside it, takes the focus, not Delete far below.
	await expect(digest.getByRole("button", { name: "Listen" })).toBeFocused();
});

test("a source that no longer exists falls back to the Stream", async ({
	page,
}) => {
	const sent = await serve(page);
	await page.goto("/digests?source=99");
	const form = page.getByRole("region", { name: "Write a digest" });
	await expect(form.getByRole("button", { name: /From/ })).toContainText(
		"Stream (all sources)",
	);
	await expect(form.getByRole("status")).toHaveText(
		"4 unread articles · 3 stories",
	);
	expect(sent.estimates.at(-1)).toBe("?days=1");
});

const AUDIO_ESTIMATE: AudioEstimate = { seconds: 700, cost: 0.034 };

const SCRIPT = `Bonjour, voici votre synthèse du jour.

Le Parlement a voté le budget mardi soir.`;

const MADE: DigestAudio = {
	status: "ready",
	progress: null,
	error: null,
	script: SCRIPT,
	file: true,
	seconds: 690,
	created_at: "2026-11-20T09:00:00Z",
};

/** Digest 5 whose audio goes through `states` (each read moves on to the
    next) once started; records the starts and cancels. */
async function serveAudio(
	page: Page,
	first: DigestAudio,
	states: DigestAudio[],
	start: { status: number; contentType: string; body: string } | null = null,
) {
	await serveStatus(page, { time_zone: "Europe/Paris" }, [SOURCE]);
	const sent = { starts: 0, cancels: 0 };
	let audio = first;
	let next = 0;
	await page.route("/api/digests/5", (route) => {
		if (audio.status === "making" && next < states.length)
			audio = states[next++] ?? audio;
		return route.fulfill({ json: { ...DIGEST, audio } });
	});
	await page.route("/api/digests/5/audio/estimate", (route) =>
		route.fulfill({ json: AUDIO_ESTIMATE }),
	);
	await page.route("/api/digests/5/audio", (route) => {
		// The file itself, at the same address, is not a start.
		if (route.request().method() !== "POST") return route.fallback();
		sent.starts += 1;
		if (start) return route.fulfill(start);
		// The script stays, to be spoken again.
		audio = {
			...DIGEST.audio,
			script: audio.script,
			status: "making",
			progress: 0,
		};
		return route.fulfill({ status: 202, json: audio });
	});
	await page.route("/api/digests/5/audio/cancel", (route) => {
		sent.cancels += 1;
		audio = { ...audio, status: "cancelled", progress: null };
		return route.fulfill({ status: 204 });
	});
	return sent;
}

test("an audio digest is made, with its progress, a toast and the transcript", async ({
	page,
}) => {
	const making = { ...DIGEST.audio, status: "making", progress: 0.5 } as const;
	const sent = await serveAudio(page, DIGEST.audio, [making, MADE]);
	await page.goto("/digests/5");
	const audio = page.getByRole("region", { name: "Audio digest" });
	await audio
		.getByRole("button", { name: "Create audio digest · ~12 min · ~$0.03" })
		.click();
	const progress = audio.getByRole("progressbar", {
		name: "Making the audio digest…",
	});
	await expect(progress).toHaveJSProperty("value", 0.5);
	// The pressed button is gone: the focus is on Cancel.
	await expect(audio.getByRole("button", { name: "Cancel" })).toBeFocused();
	await expectAccessibleInBothSchemes(page, { screenshot: "digest-audio" });

	const toast = page.getByRole("alertdialog").filter({
		hasText: "Audio digest ready",
	});
	await expect(toast).toBeVisible();
	await expect(progress).toHaveCount(0);
	await expect(audio.getByText("Audio digest · 12 min")).toBeVisible();
	await expect(audio.getByRole("button", { name: /Create/ })).toHaveCount(0);
	await audio.getByRole("button", { name: "Transcript" }).click();
	await expect(audio.getByText("Le Parlement a voté")).toBeVisible();
	expect(sent.starts).toBe(1);
});

test("a cancelled audio digest can be made again", async ({ page }) => {
	const making = { ...DIGEST.audio, status: "making", progress: 0 } as const;
	const sent = await serveAudio(page, making, []);
	await page.goto("/digests/5");
	const audio = page.getByRole("region", { name: "Audio digest" });
	await audio.getByRole("button", { name: "Cancel" }).click();
	await expect(audio.getByText("Audio digest cancelled.")).toBeVisible();
	await expect(
		audio.getByRole("button", { name: /Create audio digest/ }),
	).toBeFocused();
	expect(sent.cancels).toBe(1);
});

test("a pruned audio digest keeps its transcript, with Re-create audio", async ({
	page,
}) => {
	await serveAudio(page, { ...MADE, file: false }, []);
	await page.goto("/digests/5");
	const audio = page.getByRole("region", { name: "Audio digest" });
	await expect(audio.getByText(/Its audio file was deleted/)).toBeVisible();
	await expect(
		audio.getByRole("button", { name: "Re-create audio · ~12 min · ~$0.03" }),
	).toBeVisible();
	await audio.getByRole("button", { name: "Transcript" }).click();
	await expect(audio.getByText("Le Parlement a voté")).toBeVisible();
	await expectAccessibleInBothSchemes(page, { screenshot: "digest-pruned" });
	// Made again, it keeps showing the transcript it speaks.
	await audio.getByRole("button", { name: /Re-create audio/ }).click();
	await expect(
		audio.getByRole("progressbar", { name: "Making the audio digest…" }),
	).toBeVisible();
	await expect(audio.getByText("Le Parlement a voté")).toBeVisible();
});

test("a failed first audio keeps its transcript and offers Create again", async ({
	page,
}) => {
	await serveAudio(
		page,
		{
			...DIGEST.audio,
			status: "failed",
			error: { code: "ai_unreachable", detail: "Down.", said: null },
			script: SCRIPT,
		},
		[],
	);
	await page.goto("/digests/5");
	const audio = page.getByRole("region", { name: "Audio digest" });
	await expect(
		audio.getByRole("button", {
			name: "Create audio digest · ~12 min · ~$0.03",
		}),
	).toBeVisible();
	await audio.getByRole("button", { name: "Transcript" }).click();
	await expect(audio.getByText("Le Parlement a voté")).toBeVisible();
});

test("an audio digest that can't start or failed says why, with a link", async ({
	page,
}) => {
	const failed: DigestAudio = {
		...DIGEST.audio,
		status: "failed",
		error: { code: "ai_bad_key", detail: "Bad key", said: null },
	};
	await serveAudio(page, failed, [], {
		status: 409,
		contentType: "application/problem+json",
		body: JSON.stringify({
			code: "speech_no_voice",
			detail: "Choose a voice for Speech first.",
		}),
	});
	await page.goto("/digests/5");
	const audio = page.getByRole("region", { name: "Audio digest" });
	await expect(
		audio.getByText(/refused the API key/).getByRole("link"),
	).toHaveText("AI providers");
	await audio.getByRole("button", { name: /Create audio digest/ }).click();
	await expect(
		page.getByRole("alertdialog").filter({
			hasText: "Choose a voice for Speech first.",
		}),
	).toBeVisible();
});

test("without a voice, the audio digest offers the setup link, not a button", async ({
	page,
}) => {
	const sent = await serveAudio(page, DIGEST.audio, []);
	await page.route("/api/digests/5/audio/estimate", (route) =>
		route.fulfill({
			status: 409,
			contentType: "application/problem+json",
			body: JSON.stringify({
				code: "speech_no_voice",
				detail: "Choose a voice for Speech first.",
			}),
		}),
	);
	await page.goto("/digests/5");
	const audio = page.getByRole("region", { name: "Audio digest" });
	await expect(
		audio.getByText("Choose a voice for Speech first.").getByRole("link"),
	).toHaveText("AI models & usage");
	await expect(audio.getByRole("button", { name: /audio/ })).toHaveCount(0);
	expect(sent.starts).toBe(0);
});
