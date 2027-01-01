// SPDX-License-Identifier: AGPL-3.0-only

import { afterEach, expect, test, vi } from "vitest";
import {
	DEVICE_ANSWER_MS,
	type DeviceStep,
	LINE_ANSWER_MS,
	linked,
	translateOnDevice,
	translatorTag,
} from "./device";
import type { Part } from "./translation";

const RUNS = {
	title: "Der Titel",
	text_hash: "abc",
	runs: [
		{ text: "Erster Absatz.\n\nZweiter Absatz.", translated: true },
		{ text: "\n```\ncode\n```\n", translated: false },
		{ text: "Ende.", translated: true },
	],
};

function serve(runs = RUNS) {
	const fetch = vi.fn(async () => Response.json(runs));
	vi.stubGlobal("fetch", fetch);
	return fetch;
}

afterEach(() => vi.unstubAllGlobals());

/** The runs of a translation the device made. */
function runsOf(made: Awaited<ReturnType<typeof translateOnDevice>>) {
	return made && made !== "own" ? made.runs : undefined;
}

/** A browser whose translator answers `availability` for every pair and
    writes "fr:" before each input; `quota` caps an input's length. */
function browser({
	availability = "available",
	detected = [{ detectedLanguage: "de", confidence: 0.9 }],
	quota = 1000,
	fail = false,
}: {
	availability?: string;
	detected?: { detectedLanguage: string; confidence: number }[];
	quota?: number;
	fail?: boolean;
} = {}) {
	const asked: unknown[] = [];
	const destroyed = vi.fn();
	return {
		asked,
		destroyed,
		Translator: {
			availability: async (options: unknown) => {
				asked.push(options);
				return availability;
			},
			create: async (options: {
				signal?: AbortSignal;
				monitor?: (monitor: {
					addEventListener: (
						type: string,
						listener: (event: { loaded: number }) => void,
					) => void;
				}) => void;
			}) => {
				if (options.signal?.aborted)
					throw new DOMException("Stop", "AbortError");
				if (availability !== "available")
					options.monitor?.({
						addEventListener: (_, listener) => {
							listener({ loaded: 0.5 });
							listener({ loaded: 1 });
						},
					});
				return {
					inputQuota: quota,
					measureInputUsage: async (input: string) => input.length,
					translate: async (input: string) => {
						if (fail) throw new Error("broken");
						return `fr:${input}`;
					},
					destroy: destroyed,
				};
			},
		},
		LanguageDetector: {
			availability: async () => "available",
			create: async () => ({
				detect: async () => detected,
				destroy: () => {},
			}),
		},
	};
}

function translating(
	fake: ReturnType<typeof browser>,
	lang: string | null = "de",
	signal = new AbortController().signal,
) {
	const steps: DeviceStep[] = [];
	const parts: Part[] = [];
	const made = translateOnDevice({
		id: 7,
		lang,
		target: "fr-CA",
		signal,
		onStep: (step) => steps.push(step),
		onPart: (part) => parts.push(part),
		browser: fake as never,
	});
	return { made, steps, parts };
}

test("the translator takes primary tags, and Traditional Chinese", () => {
	expect(translatorTag("fr-CA")).toBe("fr");
	expect(translatorTag("zh-Hans")).toBe("zh");
	expect(translatorTag("zh-Hant-TW")).toBe("zh-Hant");
	expect(translatorTag("zh-TW")).toBe("zh-Hant");
});

test("each translated run is translated line by line, kept runs not", async () => {
	const fetch = serve();
	const fake = browser();
	const { made, steps, parts } = translating(fake);
	expect(await made).toEqual({
		text_hash: "abc",
		title: "fr:Der Titel",
		runs: ["fr:Erster Absatz.\n\nfr:Zweiter Absatz.", null, "fr:Ende."],
	});
	expect(fetch).toHaveBeenCalledWith(
		"/api/items/7/translation/runs",
		expect.anything(),
	);
	expect(fake.asked).toEqual([{ sourceLanguage: "de", targetLanguage: "fr" }]);
	expect(steps).toEqual([{ step: "translating" }]);
	expect(parts.map((part) => part.index)).toEqual([0, 1, 2]);
	expect(parts[0]?.title).toBe("fr:Der Titel");
	expect(parts[1]?.text).toBe("\n```\ncode\n```\n");
	expect(fake.destroyed).toHaveBeenCalled();
});

test("the runs already asked are used, not asked again", async () => {
	const fetch = serve();
	const made = translateOnDevice({
		id: 7,
		lang: "de",
		target: "fr",
		signal: new AbortController().signal,
		onStep: () => {},
		onPart: () => {},
		browser: browser() as never,
		asked: Promise.resolve(RUNS),
	});
	expect(runsOf(await made)).toEqual([
		"fr:Erster Absatz.\n\nfr:Zweiter Absatz.",
		null,
		"fr:Ende.",
	]);
	expect(fetch).not.toHaveBeenCalled();
});

test("a pair not downloaded yet shows its download's progress", async () => {
	serve();
	const { made, steps } = translating(
		browser({ availability: "downloadable" }),
	);
	await made;
	expect(steps).toEqual([
		{ step: "downloading", from: "de", loaded: 0 },
		{ step: "downloading", from: "de", loaded: 0.5 },
		{ step: "downloading", from: "de", loaded: 1 },
		{ step: "translating" },
	]);
});

test("without a language, the detected one is used when sure", async () => {
	serve();
	const sure = browser();
	expect(await translating(sure, null).made).not.toBeNull();
	expect(sure.asked).toEqual([{ sourceLanguage: "de", targetLanguage: "fr" }]);
	serve();
	const unsure = browser({
		detected: [{ detectedLanguage: "de", confidence: 0.3 }],
	});
	expect(await translating(unsure, null).made).toBeNull();
	expect(unsure.asked).toEqual([]);
});

test("an article found to be in the target language is said to be", async () => {
	serve();
	const fake = browser({
		detected: [{ detectedLanguage: "fr", confidence: 0.99 }],
	});
	expect(await translating(fake, null).made).toBe("own");
	expect(fake.asked).toEqual([]);
});

test("the provider translates when the device can't", async () => {
	const fetch = serve();
	// An unavailable pair: not even the runs are asked for.
	expect(
		await translating(browser({ availability: "unavailable" })).made,
	).toBeNull();
	expect(fetch).not.toHaveBeenCalled();
	// The article already in the target language.
	expect(await translating(browser(), "fr").made).toBeNull();
	// A translator that fails.
	expect(await translating(browser({ fail: true })).made).toBeNull();
	// No translator at all.
	expect(await translating({} as never).made).toBeNull();
});

test("a block over the translator's quota leaves its run to the provider", async () => {
	serve();
	const { made } = translating(browser({ quota: 14 }));
	expect(runsOf(await made)).toEqual([null, null, "fr:Ende."]);
});

test("Stop rejects", async () => {
	serve();
	const stop = new AbortController();
	stop.abort();
	await expect(
		translating(browser(), "de", stop.signal).made,
	).rejects.toThrow();
});

test("a browser that never answers leaves the article to the provider", async () => {
	vi.useFakeTimers();
	try {
		const fetch = serve();
		const silent = browser();
		silent.Translator.availability = () => new Promise(() => {});
		const known = translating(silent).made;
		await vi.advanceTimersByTimeAsync(DEVICE_ANSWER_MS);
		expect(await known).toBeNull();
		expect(fetch).not.toHaveBeenCalled();
		// Nor its language detector, for an article without a language.
		serve();
		const deaf = browser();
		deaf.LanguageDetector.availability = () => new Promise(() => {});
		const detecting = translating(deaf, null).made;
		await vi.advanceTimersByTimeAsync(DEVICE_ANSWER_MS);
		expect(await detecting).toBeNull();
		expect(deaf.asked).toEqual([]);
	} finally {
		vi.useRealTimers();
	}
});

test("each line is translated alone, its list, quote, heading and table marks kept", async () => {
	serve({
		title: "Der Titel",
		text_hash: "abc",
		runs: [
			{
				text: "## Kopf\n\n- eins\n  - zwei\n1. drei\n\n> Zitat\n> weiter\n\n| A | B |\n|---|---|\n| x | y |",
				translated: true,
			},
		],
	});
	const fake = browser();
	const translate = vi.fn(async (input: string) => `fr:${input}`);
	const create = fake.Translator.create;
	fake.Translator.create = async (options) => ({
		...(await create(options)),
		translate,
	});
	const { made } = translating(fake);
	expect(runsOf(await made)).toEqual([
		"## fr:Kopf\n\n- fr:eins\n  - fr:zwei\n1. fr:drei\n\n> fr:Zitat\n> fr:weiter\n\n| fr:A | fr:B |\n|---|---|\n| fr:x | fr:y |",
	]);
	// No input holds a line break, which the browser's translator drops.
	for (const [input] of translate.mock.calls) expect(input).not.toMatch(/\n/);
});

test("a line break in an answer joins its line", async () => {
	serve({
		title: "T",
		text_hash: "abc",
		runs: [{ text: "- eins\n- zwei", translated: true }],
	});
	const fake = browser();
	const create = fake.Translator.create;
	fake.Translator.create = async (options) => ({
		...(await create(options)),
		translate: async (input: string) => `fr:\n${input}\n`,
	});
	expect(runsOf(await translating(fake).made)).toEqual([
		"- fr: eins\n- fr: zwei",
	]);
});

test("a run the translator fails on goes to the provider, the others stay", async () => {
	serve();
	const fake = browser();
	const create = fake.Translator.create;
	fake.Translator.create = async (options) => ({
		...(await create(options)),
		translate: async (input: string) => {
			if (input === "Zweiter Absatz." || input === "Der Titel")
				throw new DOMException("Other generic failures", "UnknownError");
			return `fr:${input}`;
		},
	});
	const { made, parts } = translating(fake);
	expect(await made).toEqual({
		text_hash: "abc",
		title: "",
		runs: [null, null, "fr:Ende."],
	});
	// Shown as written until the provider's comes, with the original title.
	expect(parts[0]).toEqual({
		index: 0,
		text: "Erster Absatz.\n\nZweiter Absatz.",
	});
});

test("a translator that stops answering leaves the rest to the provider", async () => {
	vi.useFakeTimers();
	try {
		serve();
		const fake = browser();
		const create = fake.Translator.create;
		fake.Translator.create = async (options) => ({
			...(await create(options)),
			translate: (input: string) => {
				return input === "Ende."
					? new Promise<string>(() => {})
					: Promise.resolve(`fr:${input}`);
			},
		});
		const { made } = translating(fake);
		await vi.advanceTimersByTimeAsync(LINE_ANSWER_MS);
		expect(await made).toEqual({
			text_hash: "abc",
			title: "fr:Der Titel",
			runs: ["fr:Erster Absatz.\n\nfr:Zweiter Absatz.", null, null],
		});
	} finally {
		vi.useRealTimers();
	}
});

/** Translates as the browser's translator was seen to (Chrome, French into
    Arabic): it adds a space before a link's address, and rewrites any
    address's words. */
function chromeLike(sent: string[]) {
	return async (text: string) => {
		sent.push(text);
		return `ar:${text}`
			.replaceAll("](", "] (")
			.replace(/https?:\/\/\S+/g, (url) => url.replace("economie", "economy"));
	};
}

test("a link's address goes as a number and comes back as written", async () => {
	const sent: string[] = [];
	const text =
		"Comme [l’indique](https://lemonde.fr/economie/a_1.html?utm=x&y=1) Le Monde, un [amendement](https://an.fr/a(1)) passe.";
	expect(await linked(text, chromeLike(sent))).toBe(
		"ar:Comme [l’indique](https://lemonde.fr/economie/a_1.html?utm=x&y=1) Le Monde, un [amendement](https://an.fr/a(1)) passe.",
	);
	expect(sent).toEqual([
		"Comme [l’indique](1) Le Monde, un [amendement](2) passe.",
	]);
});

test("images, autolinks, bare addresses and code are never sent", async () => {
	const sent: string[] = [];
	const text =
		"Voir ![schéma](https://x.fr/economie.png) et <https://x.fr/economie> ou https://x.fr/economie/a, puis [[PDF](https://x.fr/economie.pdf)] avec `economie()` ici.";
	expect(await linked(text, chromeLike(sent))).toBe(
		"ar:Voir ![schéma](https://x.fr/economie.png) ar:et <https://x.fr/economie> ar:ou https://x.fr/economie/a, ar:puis [[PDF](https://x.fr/economie.pdf)] avec `economie()` ar:ici.",
	);
	for (const each of sent) expect(each).not.toMatch(/economie/);
});

test("a link the translator loses is translated part by part, in place", async () => {
	const sent: string[] = [];
	const text =
		"Comme nous [l’expliquions](https://next.ink/1/), le texte passe.";
	const answer = await linked(text, async (part) => {
		sent.push(part);
		// The link's brackets dropped, as seen.
		return part.includes("](")
			? "ar:Comme nous l’expliquions (1), le texte passe."
			: `ar:${part}`;
	});
	expect(answer).toBe(
		"ar:Comme nous [ar:l’expliquions](https://next.ink/1/)ar:, le texte passe.",
	);
	expect(sent.slice(1)).toEqual([
		"Comme nous",
		"l’expliquions",
		", le texte passe.",
	]);
});
