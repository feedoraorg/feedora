import { api } from "../../lib/api";
import type { DeviceTranslation } from "../../lib/apiTypes";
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
	| "unavailable"
	| "downloadable"
	| "downloading"
	| "available";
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

/** `promise`'s answer, rejected when it takes over `DEVICE_ANSWER_MS`. */
function answered<T>(promise: Promise<T>): Promise<T> {
	let timer: ReturnType<typeof setTimeout> | undefined;
	const late = new Promise<never>((_, reject) => {
		timer = setTimeout(
			() => reject(new Error("The browser didn't answer.")),
			DEVICE_ANSWER_MS,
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

/** A run's blocks and the blank lines between them, in order: joined, they
    are the run again. */
export function pieces(run: string): string[] {
	return run.split(/(\n[ \t]*\n+)/);
}

/** Translates the article `id` into `target` with the browser's own
    translator, run by run (`onPart`), and gives what `POST …/translation`
    takes as `device`; null when the browser can't (no translator, an
    unknown language, a pair or device it doesn't support, any failure), so
    the provider translates instead. Must start within a press: a model the
    browser hasn't downloaded yet downloads only then (`onStep`). An abort
    through `signal` rejects. */
export async function translateOnDevice({
	id,
	lang,
	target,
	signal,
	onStep,
	onPart,
	browser = self as unknown as Browser,
}: {
	id: number;
	lang: string | null;
	target: string;
	signal: AbortSignal;
	onStep: (step: DeviceStep) => void;
	onPart: (part: Part) => void;
	browser?: Browser;
}): Promise<DeviceTranslation | null> {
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
		const given = await api("get", "/api/items/{item_id}/translation/runs", {
			path: { item_id: id },
			signal,
		});
		if (!known) {
			const text = given.runs
				.filter((run) => run.translated)
				.map((run) => run.text)
				.join("\n\n");
			const found = await detected(browser, `${given.title}\n\n${text}`);
			translator = found
				? await created(translators, found, target, signal, onStep)
				: undefined;
		}
		if (!translator) return null;
		onStep({ step: "translating" });
		const title = await translator.translate(given.title, { signal });
		const runs: (string | null)[] = [];
		for (const [index, run] of given.runs.entries()) {
			const text = run.translated
				? await translatedRun(translator, run.text, signal)
				: null;
			runs.push(text);
			onPart({
				index,
				text: text ?? run.text,
				...(index === 0 && { title }),
			});
		}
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

/** A run translated a block at a time; null when a block is too big for
    the translator, so the provider translates the run. */
async function translatedRun(
	translator: Translator,
	run: string,
	signal: AbortSignal,
): Promise<string | null> {
	const done: string[] = [];
	for (const piece of pieces(run)) {
		if (!piece.trim()) {
			done.push(piece);
			continue;
		}
		if ((await translator.measureInputUsage(piece)) > translator.inputQuota) {
			return null;
		}
		done.push(await translator.translate(piece, { signal }));
	}
	return done.join("");
}
