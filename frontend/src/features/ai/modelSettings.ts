// SPDX-License-Identifier: AGPL-3.0-only

import type {
	Model,
	ModelSetting,
	ModelSettingChange,
	ModelSettings,
} from "../../lib/apiTypes";

// The lowest limit the server takes.
export const MIN_INPUT_TOKENS = 4_000;
// The limit the server gives a model whose provider names none.
const GUESSED_INPUT_TOKENS = 32_000;
// Request fields Feedora sets itself (architecture §11.1).
const RESERVED = ["model", "messages", "stream"];
const SPEECH_RESERVED = ["model", "input", "voice", "response_format"];

// The voices known for a speech model (architecture §11.1): OpenAI's, and
// ElevenLabs' premade ones as OpenRouter names them.
const OPENAI_VOICES = [
	"alloy",
	"ash",
	"ballad",
	"coral",
	"echo",
	"fable",
	"nova",
	"onyx",
	"sage",
	"shimmer",
	"verse",
];
const ELEVENLABS_VOICES = [
	"adam",
	"alice",
	"bella",
	"bill",
	"brian",
	"callum",
	"charlie",
	"chris",
	"daniel",
	"eric",
	"george",
	"harry",
	"jessica",
	"laura",
	"liam",
	"lily",
	"matilda",
	"river",
	"roger",
	"sarah",
	"will",
];

/** The voices known for a speech model: the ones its provider lists, else
    ElevenLabs' for an `elevenlabs/` one, OpenAI's for OpenAI's speech
    models, else none (any name works). */
export function voicesFor(
	model: string | null,
	models: readonly Model[] = [],
): readonly string[] {
	const listed = models.find((entry) => entry.id === model?.trim())?.voices;
	if (listed?.length) return listed;
	const id = (model ?? "").trim().toLowerCase();
	if (id.startsWith("elevenlabs/")) return ELEVENLABS_VOICES;
	if (/^(openai\/)?(tts-|gpt-[^/]*tts)/.test(id)) return OPENAI_VOICES;
	return [];
}

/** The whole setting with `model` in place: the server fills in the new
    model's limit, and the prices come from the provider's list, empty when
    it doesn't give them. */
export function withModel(
	setting: ModelSetting,
	model: string,
	models: readonly Model[],
): ModelSettingChange {
	const id = model.trim();
	const listed = models.find((entry) => entry.id === id);
	const { max_input_tokens: _limit, ...rest } = setting;
	return {
		...rest,
		model: id,
		price_in: listed?.price_in ?? null,
		price_out: listed?.price_out ?? null,
	};
}

/** Whether a setting's limit is the server's starting value, as the
    provider's list gives its model no context length. */
export function isLimitGuessed(
	{ model, max_input_tokens }: ModelSetting,
	models: readonly Model[],
): boolean {
	return (
		max_input_tokens === GUESSED_INPUT_TOKENS &&
		!models.find((entry) => entry.id === model)?.context_length
	);
}

/** The whole Speech setting with `model` in place. Its price is per 1M
    characters: a list's price per input token is one only for a model
    listed as a speech one with an output price of 0 (OpenRouter puts a
    rate per second there, and an unknown one is unknown); otherwise the new model starts without
    one. The voice stays unless it is one of the old model's known voices
    that the new one doesn't have; then, and when there is none, the new
    model's first known voice is picked. */
export function withSpeechModel(
	setting: ModelSetting,
	model: string,
	models: readonly Model[] = [],
): ModelSettingChange {
	const id = model.trim();
	const listed = models.find((entry) => entry.id === id);
	const perCharacter =
		listed?.outputs?.includes("speech") && listed.price_out === 0;
	const known = voicesFor(id, models);
	const kept =
		setting.voice !== null &&
		(known.includes(setting.voice) ||
			!voicesFor(setting.model, models).includes(setting.voice));
	const { max_input_tokens: _limit, ...rest } = setting;
	return {
		...rest,
		model: id,
		price_in: perCharacter ? (listed?.price_in ?? null) : null,
		voice: kept ? setting.voice : (known[0] ?? setting.voice),
	};
}

/** The listed models a setting can use: speech ones for Speech, text ones
    for the others, and those whose provider doesn't say for all. */
export function modelsFor(
	models: readonly Model[],
	kind: keyof ModelSettings,
): Model[] {
	const output = kind === "speech" ? "speech" : "text";
	return models.filter((model) => model.outputs?.includes(output) ?? true);
}

/** Whether a provider is OpenRouter, the one that takes a routing mode
    (architecture §11.1). */
export function isOpenRouter(baseUrl: string): boolean {
	try {
		return new URL(baseUrl).hostname === "openrouter.ai";
	} catch {
		return false;
	}
}

/** The listed models whose id contains `input`, whatever its case. */
export function matchingModels(
	models: readonly Model[],
	input: string,
): Model[] {
	const query = input.trim().toLowerCase();
	return models.filter((model) => model.id.toLowerCase().includes(query));
}

/** A typed token limit, undefined unless a whole number of at least 4,000;
    spaces between digit groups are allowed. */
export function parseTokens(text: string): number | undefined {
	const digits = text.replace(/\s/g, "");
	if (!/^\d+$/.test(digits)) return undefined;
	const tokens = Number(digits);
	return tokens >= MIN_INPUT_TOKENS && Number.isSafeInteger(tokens)
		? tokens
		: undefined;
}

/** A typed price per 1M tokens: null when empty (unknown), undefined when
    it isn't a number of 0 or more. A decimal comma is read as a point. */
export function parsePrice(text: string): number | null | undefined {
	const trimmed = text.trim().replace(",", ".");
	if (!trimmed) return null;
	if (!/^\d+(\.\d+)?$/.test(trimmed)) return undefined;
	return Number(trimmed);
}

/** A stored price as its field shows it: in the regional format, with no
    grouping, so `parsePrice` reads it back ("0,25" in French); empty when
    unknown. */
export function priceText(price: number | null, locale: string): string {
	return price === null
		? ""
		: new Intl.NumberFormat(locale, {
				useGrouping: false,
				maximumFractionDigits: 20,
				numberingSystem: "latn",
			}).format(price);
}

/** Typed extra request JSON: null when empty, else an object without the
    fields Feedora sets itself. */
export function parseExtraJson(
	text: string,
	isSpeech = false,
):
	| { value: Record<string, unknown> | null }
	| { error: "object" | "reserved" } {
	if (!text.trim()) return { value: null };
	let value: unknown;
	try {
		value = JSON.parse(text);
	} catch {
		return { error: "object" };
	}
	if (typeof value !== "object" || value === null || Array.isArray(value)) {
		return { error: "object" };
	}
	if (
		(isSpeech ? SPEECH_RESERVED : RESERVED).some((key) =>
			Object.hasOwn(value, key),
		)
	) {
		return { error: "reserved" };
	}
	return { value: value as Record<string, unknown> };
}
