// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { setCatalog } from "../../lib/i18n";
import fr from "../../locales/fr.json";
import {
	hostRange,
	inUseMessage,
	isSameServer,
	keyLabel,
	PRESET_GROUPS,
	presetOf,
	urlProblem,
} from "./providers";

test("groups the presets by where they run, each sorted by name", () => {
	expect(
		PRESET_GROUPS.map(({ id, presets }) => [id, presets.map((p) => p.name)]),
	).toEqual([
		["cloud", ["Anthropic", "Google Gemini", "OpenAI", "OpenRouter"]],
		["local", ["LM Studio", "Ollama"]],
		["other", [""]],
	]);
	for (const { presets } of PRESET_GROUPS) {
		const names = presets.map((preset) => preset.name);
		expect(names).toEqual(names.toSorted((a, b) => a.localeCompare(b)));
	}
});

test("a preset fills a name and a base URL, Custom none", () => {
	expect(presetOf("openai")).toEqual({
		id: "openai",
		name: "OpenAI",
		baseUrl: "https://api.openai.com/v1",
	});
	expect(presetOf("ollama")?.baseUrl).toBe("http://<host>:11434/v1");
	expect(presetOf("custom")).toEqual({ id: "custom", name: "", baseUrl: "" });
	expect(presetOf("nope")).toBeUndefined();
});

test("finds the host a local preset leaves to type", () => {
	expect(hostRange("http://<host>:1234/v1")).toEqual([7, 13]);
	expect(hostRange("https://api.openai.com/v1")).toBeNull();
});

test("checks the base URL before it is sent", () => {
	expect(urlProblem("")).toBe("missing");
	expect(urlProblem("  ")).toBe("missing");
	expect(urlProblem("api.openai.com/v1")).toBe("scheme");
	expect(urlProblem("ftp://example.com")).toBe("scheme");
	expect(urlProblem("http://<host>:11434/v1")).toBe("host");
	expect(urlProblem(" HTTPS://api.openai.com/v1 ")).toBeNull();
	expect(urlProblem("http://192.168.1.20:1234/v1")).toBeNull();
});

test("a key's server is its scheme, host and port", () => {
	const stored = "https://api.example.com/v1";
	expect(isSameServer(stored, "https://API.example.com:443/v2")).toBe(true);
	expect(isSameServer(stored, " https://api.example.com/v1 ")).toBe(true);
	expect(isSameServer(stored, "https://api.example.org/v1")).toBe(false);
	expect(isSameServer(stored, "http://api.example.com/v1")).toBe(false);
	expect(isSameServer(stored, "https://api.example.com:8443/v1")).toBe(false);
	// Not an address yet, while it is typed.
	expect(isSameServer(stored, "https://")).toBe(true);
	expect(isSameServer("http://<host>:1234/v1", stored)).toBe(true);
});

test("shows a key by its last characters, or asks for it again", () => {
	const provider = { key_last4: "abcd", needs_key: false };
	expect(keyLabel(provider)).toBe("Key ••••abcd");
	expect(keyLabel({ key_last4: null, needs_key: false })).toBe("No key");
	expect(keyLabel({ key_last4: null, needs_key: true })).toBe("Re-enter key");
});

test("names the settings that keep a provider from being deleted", () => {
	expect(inUseMessage(["text"], "en")).toBe(
		"Text generation uses this provider. Choose another provider for it first.",
	);
	expect(inUseMessage(["text", "chat"], "en")).toBe(
		"Text generation and Chat use this provider. Choose another provider for them first.",
	);
});

test("names them in French too", () => {
	setCatalog("fr", fr);
	try {
		expect(inUseMessage(["text", "chat"], "fr")).toBe(
			"Génération de texte et Conversation utilisent ce fournisseur. Choisissez-en d’abord un autre pour ces réglages.",
		);
		expect(keyLabel({ key_last4: "abcd", needs_key: false })).toBe(
			"Clé ••••abcd",
		);
	} finally {
		setCatalog("en", {});
	}
});
