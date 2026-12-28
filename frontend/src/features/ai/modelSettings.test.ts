// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import type { ModelSetting } from "../../lib/apiTypes";
import {
	isLimitGuessed,
	isOpenRouter,
	matchingModels,
	modelsFor,
	parseExtraJson,
	parsePrice,
	parseTokens,
	priceText,
	voicesFor,
	withModel,
	withSpeechModel,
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
	routing: "balanced",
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
		routing: "balanced",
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

test("a price field shows the regional decimal separator and reads it back", () => {
	expect(priceText(null, "fr-FR")).toBe("");
	expect(priceText(0.25, "en-US")).toBe("0.25");
	expect(priceText(0.25, "fr-FR")).toBe("0,25");
	// No grouping, and every digit kept.
	expect(priceText(1234.5678, "fr-FR")).toBe("1234,5678");
	expect(priceText(0.0000375, "en-US")).toBe("0.0000375");
	expect(parsePrice(priceText(1234.5678, "de-DE"))).toBe(1234.5678);
});

test("reads extra request JSON as an object Feedora's own fields stay out of", () => {
	expect(parseExtraJson("")).toEqual({ value: null });
	expect(parseExtraJson('{"top_p": 0.9}')).toEqual({ value: { top_p: 0.9 } });
	expect(parseExtraJson("[1]")).toEqual({ error: "object" });
	expect(parseExtraJson("{")).toEqual({ error: "object" });
	expect(parseExtraJson('{"model": "x"}')).toEqual({ error: "reserved" });
});

test("a speech model suggests its provider's voices", () => {
	expect(voicesFor("elevenlabs/eleven-v3")).toContain("george");
	expect(voicesFor("ElevenLabs/Eleven-V4")).toContain("george");
	for (const model of [
		"tts-1",
		"tts-1-hd",
		"gpt-4o-mini-tts",
		"openai/gpt-4o-mini-tts",
	]) {
		expect(voicesFor(model)).toContain("alloy");
	}
	expect(voicesFor("kokoro")).toEqual([]);
	expect(voicesFor(null)).toEqual([]);
});

test("a new speech model keeps the voice unless it belonged to the old model", () => {
	const speech = { ...SETTING, model: "tts-1", voice: "nova", price_in: 15 };
	expect(withSpeechModel(speech, " tts-1-hd ")).toMatchObject({
		model: "tts-1-hd",
		voice: "nova",
		// Not listed: no price per character.
		price_in: null,
	});
	expect(withSpeechModel(speech, "elevenlabs/eleven-v3").voice).toBe("adam");
	expect(withSpeechModel(speech, "kokoro").voice).toBe("nova");
	// A voice no list knows, such as an ElevenLabs voice ID, stays.
	const own = { ...speech, voice: "JBFqnCBsd6RMkjVDRZzb" };
	expect(withSpeechModel(own, "elevenlabs/eleven-v3").voice).toBe(
		"JBFqnCBsd6RMkjVDRZzb",
	);
	expect(withSpeechModel({ ...speech, voice: null }, "kokoro").voice).toBe(
		null,
	);
	expect(withSpeechModel(speech, "x")).not.toHaveProperty("max_input_tokens");
});

test("speech's extra JSON can't set the fields of a speech request", () => {
	expect(parseExtraJson('{"messages": []}', true)).toEqual({
		value: { messages: [] },
	});
	for (const key of ["model", "input", "voice", "response_format"]) {
		expect(parseExtraJson(`{"${key}": 1}`, true)).toEqual({
			error: "reserved",
		});
	}
});

const LISTED = [
	{
		id: "elevenlabs/eleven-v4",
		context_length: null,
		price_in: 80,
		price_out: 0,
		outputs: ["speech"],
		voices: ["george", "sarah"],
	},
	{
		id: "bytedance-seed/seed-audio-1-0",
		context_length: null,
		price_in: 0,
		price_out: 2500,
		outputs: ["speech"],
		voices: [],
	},
	{
		id: "openai/gpt-5-mini",
		context_length: 400_000,
		price_in: 0.25,
		price_out: 2,
		outputs: ["text"],
		voices: [],
	},
	// A list that doesn't say what a model answers with.
	{ id: "tts-1", context_length: null, price_in: null, price_out: null },
];

test("each setting lists the models that fit it, and those that don't say", () => {
	expect(modelsFor(LISTED, "speech").map((m) => m.id)).toEqual([
		"elevenlabs/eleven-v4",
		"bytedance-seed/seed-audio-1-0",
		"tts-1",
	]);
	for (const kind of ["text", "chat"] as const) {
		expect(modelsFor(LISTED, kind).map((m) => m.id)).toEqual([
			"openai/gpt-5-mini",
			"tts-1",
		]);
	}
});

test("a listed speech model brings its voices and its price per character", () => {
	expect(voicesFor("elevenlabs/eleven-v4", LISTED)).toEqual([
		"george",
		"sarah",
	]);
	// Listed without voices: the known ones.
	expect(voicesFor("tts-1", LISTED)).toContain("alloy");
	const speech = { ...SETTING, model: "tts-1", voice: "nova", price_in: 15 };
	expect(withSpeechModel(speech, "elevenlabs/eleven-v4", LISTED)).toMatchObject(
		{ price_in: 80, voice: "george" },
	);
	// Priced by the second, or not listed as speech: no price.
	expect(
		withSpeechModel(speech, "bytedance-seed/seed-audio-1-0", LISTED).price_in,
	).toBe(null);
	expect(withSpeechModel(speech, "tts-1", LISTED).price_in).toBe(null);
	const variable = [
		{
			id: "elevenlabs/eleven-v4",
			context_length: null,
			price_in: 0,
			price_out: null,
			outputs: ["speech"],
		},
	];
	expect(
		withSpeechModel(speech, "elevenlabs/eleven-v4", variable).price_in,
	).toBe(null);
});

test("only an openrouter.ai base URL takes a routing mode", () => {
	expect(isOpenRouter("https://openrouter.ai/api/v1")).toBe(true);
	expect(isOpenRouter("https://api.openai.com/v1")).toBe(false);
	expect(isOpenRouter("https://openrouter.ai.example.com/v1")).toBe(false);
	expect(isOpenRouter("not a url")).toBe(false);
});

test("a limit is a guess when the provider names none and it wasn't changed", () => {
	const setting = (model: string, max_input_tokens: number) =>
		({ model, max_input_tokens }) as ModelSetting;
	expect(isLimitGuessed(setting("llama3", 32_000), MODELS)).toBe(true);
	expect(isLimitGuessed(setting("my-own-model", 32_000), MODELS)).toBe(true);
	expect(isLimitGuessed(setting("llama3", 4_096), MODELS)).toBe(false);
	expect(isLimitGuessed(setting("gpt-5-mini", 32_000), MODELS)).toBe(false);
});
