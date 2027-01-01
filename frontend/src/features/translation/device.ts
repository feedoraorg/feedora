// SPDX-License-Identifier: AGPL-3.0-only

import { api } from "../../lib/api";
import type { DeviceTranslation, TranslationRuns } from "../../lib/apiTypes";
import type { Part } from "./translation";

/** The browser's built-in translator and language detector (the Translator
    and Language Detector APIs), as far as Feedora uses them. */
type Monitor = {
	addEventListener: (
		type: "downloadprogress",
		listener: (event: { loaded: number }) => void,
	) => void;
};
type Availability =
	"unavailable" | "downloadable" | "downloading" | "available";
type Pair = { sourceLanguage: string; targetLanguage: string };
type Translator = {
	inputQuota: number;
	measureInputUsage: (input: string) => Promise<number>;
	translate: (
		input: string,
		options?: { signal?: AbortSignal },
	) => Promise<string>;
	destroy: () => void;
};
type Detector = {
	detect: (
		input: string,
	) => Promise<{ detectedLanguage: string; confidence: number }[]>;
	destroy: () => void;
};
type Created<T> = {
	availability: (options: Record<string, unknown>) => Promise<Availability>;
	create: (
		options: Record<string, unknown> & {
			monitor?: (monitor: Monitor) => void;
			signal?: AbortSignal;
		},
	) => Promise<T>;
};
type Browser = {
	Translator?: Created<Translator>;
	LanguageDetector?: Created<Detector>;
};

/** The least confidence a detected language is taken with. */
const SURE = 0.5;

/** How long the browser is given to answer a question about its models:
    a browser can expose the API and never answer (a headless Chromium). A
    download has no limit: its progress shows, and Stop ends it. */
export const DEVICE_ANSWER_MS = 5000;

/** How long the translator is given for a line: one that never answers
    would leave the article "Translating…" with its end missing. */
export const LINE_ANSWER_MS = 20_000;

/** The translator stopped answering: the rest goes to the provider. */
class Silent extends Error {}

/** `promise`'s answer, rejected when it takes over `ms`. */
function answered<T>(promise: Promise<T>, ms = DEVICE_ANSWER_MS): Promise<T> {
	let timer: ReturnType<typeof setTimeout> | undefined;
	const late = new Promise<never>((_, reject) => {
		timer = setTimeout(
			() => reject(new Silent("The browser didn't answer.")),
			ms,
		);
	});
	return Promise.race([promise, late]).finally(() => clearTimeout(timer));
}

/** What the device is doing: downloading a language pair's model (`loaded`
    from 0 to 1), then translating. */
export type DeviceStep =
	| { step: "downloading"; from: string; loaded: number }
	| { step: "translating" };

/** The tag the browser's translator takes for a BCP 47 tag: its primary
    language, except Traditional Chinese. */
export function translatorTag(tag: string): string {
	const lower = tag.toLowerCase();
	if (lower === "zh-hant" || lower.startsWith("zh-hant-")) return "zh-Hant";
	if (lower === "zh-tw" || lower === "zh-hk" || lower === "zh-mo")
		return "zh-Hant";
	return lower.split("-")[0] ?? lower;
}

/** Translates the article `id` into `target` with the browser's own
    translator, run by run (`onPart`), and gives what `POST …/translation`
    takes as `device`; null when the browser can't (no translator, an
    unknown language, a pair or device it doesn't support, any failure), so
    the provider translates instead; "own" when the browser finds that an
    article without a language is in `target` already. Must start within a press: a model the
    browser hasn't downloaded yet downloads only then (`onStep`). `asked`, when
    given, is the article's runs already asked for. An abort through `signal`
    rejects. */
export async function translateOnDevice({
	id,
	lang,
	target,
	signal,
	onStep,
	onPart,
	asked,
	browser = self as unknown as Browser,
}: {
	id: number;
	lang: string | null;
	target: string;
	signal: AbortSignal;
	onStep: (step: DeviceStep) => void;
	onPart: (part: Part) => void;
	asked?: Promise<TranslationRuns>;
	browser?: Browser;
}): Promise<DeviceTranslation | "own" | null> {
	const translators = browser.Translator;
	if (!translators) return null;
	let translator: Translator | undefined;
	try {
		// The press's activation lasts a few seconds: ask for the model
		// before the runs when the article's language is known.
		const known = lang ? translatorTag(lang) : null;
		translator = known
			? await created(translators, known, target, signal, onStep)
			: undefined;
		if (known && !translator) return null;
		const given = await (asked ??
			api("get", "/api/items/{item_id}/translation/runs", {
				path: { item_id: id },
				signal,
			}));
		if (!known) {
			const text = given.runs
				.filter((run) => run.translated)
				.map((run) => run.text)
				.join("\n\n");
			const found = await detected(browser, `${given.title}\n\n${text}`);
			if (found === translatorTag(target)) return "own";
			translator = found
				? await created(translators, found, target, signal, onStep)
				: undefined;
		}
		if (!translator) return null;
		onStep({ step: "translating" });
		const device = translator;
		// A failure leaves its part to the provider, an abort ends it all; a
		// translator that stopped answering is asked nothing more.
		let isSilent = false;
		const tried = async <T>(work: () => Promise<T>): Promise<T | null> => {
			if (isSilent) return null;
			try {
				return await work();
			} catch (error) {
				if (signal.aborted) throw error;
				isSilent = error instanceof Silent;
				return null;
			}
		};
		const title =
			(await tried(() =>
				answered(device.translate(given.title, { signal }), LINE_ANSWER_MS),
			)) ?? "";
		const runs: (string | null)[] = [];
		for (const [index, run] of given.runs.entries()) {
			const text = run.translated
				? await tried(() => translatedRun(device, run.text, signal))
				: null;
			runs.push(text);
			onPart({
				index,
				text: text ?? run.text,
				...(index === 0 && title ? { title } : {}),
			});
		}
		// Nothing done on the device: the provider translates it all.
		if (!runs.some((text) => text !== null)) return null;
		return { text_hash: given.text_hash, title, runs };
	} catch (error) {
		if (signal.aborted) throw error;
		return null;
	} finally {
		translator?.destroy();
	}
}

/** A translator for the pair, downloading its model first when needed;
    none when the browser can't translate it. */
async function created(
	translators: Created<Translator>,
	source: string,
	target: string,
	signal: AbortSignal,
	onStep: (step: DeviceStep) => void,
): Promise<Translator | undefined> {
	const pair: Pair = {
		sourceLanguage: source,
		targetLanguage: translatorTag(target),
	};
	if (pair.sourceLanguage === pair.targetLanguage) return undefined;
	const availability = await answered(translators.availability(pair));
	if (availability === "unavailable") return undefined;
	const downloads = availability !== "available";
	if (downloads) {
		onStep({ step: "downloading", from: source, loaded: 0 });
	}
	const made = translators.create({
		...pair,
		signal,
		monitor: (monitor) =>
			monitor.addEventListener("downloadprogress", ({ loaded }) =>
				onStep({ step: "downloading", from: source, loaded }),
			),
	});
	if (downloads) return made;
	return answered(made).catch((error: unknown) => {
		// One that comes after all is let go.
		made.then(
			(late) => late.destroy(),
			() => {},
		);
		throw error;
	});
}

/** The language the browser detects in `text`, when it is sure enough. */
async function detected(
	browser: Browser,
	text: string,
): Promise<string | null> {
	const detectors = browser.LanguageDetector;
	if (
		!detectors ||
		(await answered(detectors.availability({}))) === "unavailable"
	) {
		return null;
	}
	const detector = await answered(detectors.create({}));
	try {
		const [best] = await answered(detector.detect(text));
		return best && best.confidence >= SURE && best.detectedLanguage !== "und"
			? translatorTag(best.detectedLanguage)
			: null;
	} finally {
		detector.destroy();
	}
}

/** A line's Markdown marks (indent, quote, list item, heading), the text
    after them, and its end; a table row's cells are lines of their own. */
const LINE =
	/^([ \t]*(?:(?:>[ \t]?)|(?:[-*+]|\d{1,9}[.)])[ \t]+|#{1,6}[ \t]+)*)(.*?)([ \t]*)$/;
const CELL = /(\|)/;
/** A link reference definition, kept as written. */
const DEFINITION = /^ {0,3}\[[^\]]+\]:/;
/** A link: its text, and its address with an optional title. */
const LINK =
	/\[([^[\]]*)\]\(([^()\s]*(?:\([^()\s]*\)[^()\s]*)*(?:\s+"[^"]*")?)\)/g;
/** A link, else what is never sent: an image, an autolink or a bare
    address, which the translator rewrites (it translates an address's
    words), or inline code. */
const ADDRESSED = new RegExp(
	`(${LINK.source})|!\\[[^\\]]*\\]\\([^)]*\\)|<[a-z][a-z0-9+.-]*:[^>\\s]*>|(?:(?:https?|ftp|mailto|tel):|www\\.)[^\\s<>()[\\]]+|\`[^\`]+\``,
	"gi",
);
/** A link as the translator gives back `[text](n)`: it may add spaces. */
const NUMBERED = /\[([^[\]]*)\]\s*\(\s*(\d+)\s*\)/g;

/** A run translated a line at a time (the translator drops line breaks,
    which hold Markdown's lists, quotes and tables together), its marks and
    addresses kept as written; null when a line is too big for the
    translator, or the translator gives nothing for one, so the provider
    translates the run. */
async function translatedRun(
	translator: Translator,
	run: string,
	signal: AbortSignal,
): Promise<string | null> {
	const plain = async (text: string): Promise<string | null> => {
		if (!/\p{L}/u.test(text)) return text;
		if ((await translator.measureInputUsage(text)) > translator.inputQuota) {
			return null;
		}
		const answer = (
			await answered(translator.translate(text, { signal }), LINE_ANSWER_MS)
		)
			.replace(/\s*\n\s*/g, " ")
			.trim();
		return answer || null;
	};
	const lines: string[] = [];
	for (const line of run.split("\n")) {
		if (DEFINITION.test(line)) {
			lines.push(line);
			continue;
		}
		const [, marks = "", text = "", end = ""] = LINE.exec(line) ?? [];
		const cells = text.startsWith("|") ? text.split(CELL) : [text];
		const done: string[] = [];
		for (const cell of cells) {
			const answer = await spaced(cell, (inner) => linked(inner, plain));
			if (answer === null) return null;
			done.push(answer);
		}
		lines.push(marks + done.join("") + end);
	}
	return lines.join("\n");
}

/** `text` translated with `translate`, its addresses never sent: images,
    autolinks and bare addresses split it, and a link's address goes as a
    number, `[text](1)`, put back after. When the translator loses or
    mangles a link, each part between links and each link's text are
    translated alone, in place. */
export async function linked(
	text: string,
	translate: (text: string) => Promise<string | null>,
): Promise<string | null> {
	const done: string[] = [];
	let at = 0;
	const prose = async (end: number) => {
		const answer = await spaced(text.slice(at, end), (inner) =>
			withLinks(inner, translate),
		);
		done.push(answer ?? "");
		return answer !== null;
	};
	for (const match of text.matchAll(ADDRESSED)) {
		// A link stays in its sentence.
		if (match[1]) continue;
		if (!(await prose(match.index))) return null;
		done.push(match[0]);
		at = match.index + match[0].length;
	}
	return (await prose(text.length)) ? done.join("") : null;
}

/** `text`'s links put back by number, else its parts one by one. */
async function withLinks(
	text: string,
	translate: (text: string) => Promise<string | null>,
): Promise<string | null> {
	const addresses: string[] = [];
	const numbered = text.replace(LINK, (_, words: string, address: string) => {
		addresses.push(address);
		return `[${words}](${addresses.length})`;
	});
	if (addresses.length === 0) return translate(text);
	const answer = await translate(numbered);
	if (answer === null) return null;
	const found: number[] = [];
	const back = answer.replace(NUMBERED, (_, words: string, n: string) => {
		// A link left without its text counts as lost.
		found.push(words.trim() ? Number(n) : 0);
		return `[${words.trim()}](${addresses[Number(n) - 1]})`;
	});
	const same = found.toSorted((a, b) => a - b);
	if (same.length === addresses.length && same.every((n, i) => n === i + 1)) {
		return back;
	}
	// Lost or mangled: the parts between links, and each link's text.
	const done: string[] = [];
	let at = 0;
	for (const match of text.matchAll(LINK)) {
		const before = await spaced(text.slice(at, match.index), translate);
		const words = await spaced(match[1] ?? "", translate);
		if (before === null || words === null) return null;
		done.push(before, `[${words}](${match[2]})`);
		at = match.index + match[0].length;
	}
	const after = await spaced(text.slice(at), translate);
	if (after === null) return null;
	done.push(after);
	return done.join("");
}

/** `text` translated with its spaces around it kept; spaces alone, as
    they are. */
async function spaced(
	text: string,
	translate: (text: string) => Promise<string | null>,
): Promise<string | null> {
	const inner = text.trim();
	if (!inner) return text;
	const answer = await translate(inner);
	if (answer === null) return null;
	const lead = text.slice(0, text.length - text.trimStart().length);
	const trail = text.slice(text.trimEnd().length);
	return lead + answer + trail;
}
