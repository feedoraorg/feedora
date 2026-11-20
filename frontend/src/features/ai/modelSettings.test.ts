import { expect, test } from "vitest";
import type { ModelSetting } from "../../lib/apiTypes";
import {
	matchingModels,
	parseExtraJson,
	parsePrice,
	parseTokens,
	withModel,
} from "./modelSettings";

const SETTING: ModelSetting = {
	provider_id: 1,
	model: "gpt-old",
	max_input_tokens: 100_000,
	price_in: 9,
	price_out: 9,
	extra_instructions: "Be brief.",
	extra_json: { top_p: 0.9 },
	voice: null,
};
const MODELS = [
	{ id: "gpt-5-mini", context_length: 400_000, price_in: 0.25, price_out: 2 },
	{ id: "llama3", context_length: null, price_in: null, price_out: null },
];

test("a new model takes its limit from the server and its prices from the list", () => {
	expect(withModel(SETTING, " gpt-5-mini ", MODELS)).toEqual({
		provider_id: 1,
		model: "gpt-5-mini",
		price_in: 0.25,
		price_out: 2,
		extra_instructions: "Be brief.",
		extra_json: { top_p: 0.9 },
		voice: null,
	});
	// Unknown prices are left empty, not kept from the old model.
	expect(withModel(SETTING, "llama3", MODELS)).toMatchObject({
		price_in: null,
		price_out: null,
	});
	expect(withModel(SETTING, "typed-model", MODELS)).toMatchObject({
		model: "typed-model",
		price_in: null,
	});
});

test("finds models by any part of their id", () => {
	expect(matchingModels(MODELS, "MINI").map((m) => m.id)).toEqual([
		"gpt-5-mini",
	]);
	expect(matchingModels(MODELS, "")).toHaveLength(2);
});

test("finds every model of a long list, not only the first ones", () => {
	const many = Array.from({ length: 400 }, (_, i) => ({
		id: `vendor/model-${i}`,
		context_length: null,
		price_in: null,
		price_out: null,
	}));
	expect(matchingModels(many, "")).toHaveLength(400);
	expect(matchingModels(many, "model").at(-1)?.id).toBe("vendor/model-399");
});

test("reads a token limit of at least 4,000", () => {
	expect(parseTokens("32000")).toBe(32_000);
	expect(parseTokens(" 4 000 ")).toBe(4_000);
	expect(parseTokens("3999")).toBeUndefined();
	expect(parseTokens("1.5")).toBeUndefined();
	expect(parseTokens("")).toBeUndefined();
});

test("reads a price per 1M tokens, empty for unknown", () => {
	expect(parsePrice("")).toBeNull();
	expect(parsePrice("0.25")).toBe(0.25);
	expect(parsePrice("0,25")).toBe(0.25);
	expect(parsePrice("-1")).toBeUndefined();
	expect(parsePrice("abc")).toBeUndefined();
});

test("reads extra request JSON as an object Feedora's own fields stay out of", () => {
	expect(parseExtraJson("")).toEqual({ value: null });
	expect(parseExtraJson('{"top_p": 0.9}')).toEqual({ value: { top_p: 0.9 } });
	expect(parseExtraJson("[1]")).toEqual({ error: "object" });
	expect(parseExtraJson("{")).toEqual({ error: "object" });
	expect(parseExtraJson('{"model": "x"}')).toEqual({ error: "reserved" });
});
