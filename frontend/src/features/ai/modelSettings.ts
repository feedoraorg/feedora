import type {
	Model,
	ModelSetting,
	ModelSettingChange,
} from "../../lib/apiTypes";

// The lowest limit the server takes.
export const MIN_INPUT_TOKENS = 4_000;
// Request fields Feedora sets itself (architecture §11.1).
const RESERVED = ["model", "messages", "stream"];
// The most models the combobox lists at once: OpenRouter has hundreds.
const SHOWN_MODELS = 100;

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

/** The listed models whose id contains `input`, whatever its case. */
export function matchingModels(
	models: readonly Model[],
	input: string,
): Model[] {
	const query = input.trim().toLowerCase();
	return models
		.filter((model) => model.id.toLowerCase().includes(query))
		.slice(0, SHOWN_MODELS);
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

/** Typed extra request JSON: null when empty, else an object without the
    fields Feedora sets itself. */
export function parseExtraJson(
	text: string,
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
	if (RESERVED.some((key) => Object.hasOwn(value, key))) {
		return { error: "reserved" };
	}
	return { value: value as Record<string, unknown> };
}
