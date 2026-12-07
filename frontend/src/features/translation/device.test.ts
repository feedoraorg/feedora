import { afterEach, expect, test, vi } from "vitest";
import {
	DEVICE_ANSWER_MS,
	type DeviceStep,
	pieces,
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

test("a run's blocks and blank lines join back into it", () => {
	const run = "One.\n\n  Two.\n \n\nThree.";
	expect(pieces(run).join("")).toBe(run);
	expect(pieces(run).filter((piece) => piece.trim())).toEqual([
		"One.",
		"  Two.",
		"Three.",
	]);
});

test("each translated run is translated block by block, kept runs not", async () => {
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
	expect((await made)?.runs).toEqual([null, null, "fr:Ende."]);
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
