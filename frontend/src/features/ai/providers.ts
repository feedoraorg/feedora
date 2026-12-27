// SPDX-License-Identifier: AGPL-3.0-only

import type { Provider } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";

/** A pair of strings that fills the Add provider dialog; nothing else knows
    which preset a provider came from (architecture §11.1). */
export type Preset = { id: string; name: string; baseUrl: string };

// Where a Local preset's server runs: `localhost` would be the container.
const HOST = "<host>";

/** The presets, grouped by where the service runs, each group by name. */
export const PRESET_GROUPS: readonly {
	id: "cloud" | "local" | "other";
	presets: readonly Preset[];
}[] = [
	{
		id: "cloud",
		presets: [
			{
				id: "anthropic",
				name: "Anthropic",
				baseUrl: "https://api.anthropic.com/v1",
			},
			{
				id: "gemini",
				name: "Google Gemini",
				baseUrl: "https://generativelanguage.googleapis.com/v1beta/openai",
			},
			{ id: "openai", name: "OpenAI", baseUrl: "https://api.openai.com/v1" },
			{
				id: "openrouter",
				name: "OpenRouter",
				baseUrl: "https://openrouter.ai/api/v1",
			},
		],
	},
	{
		id: "local",
		presets: [
			{ id: "lmstudio", name: "LM Studio", baseUrl: `http://${HOST}:1234/v1` },
			{ id: "ollama", name: "Ollama", baseUrl: `http://${HOST}:11434/v1` },
		],
	},
	// Any other OpenAI-compatible endpoint: the fields start empty.
	{ id: "other", presets: [{ id: "custom", name: "", baseUrl: "" }] },
];

export function presetOf(id: string): Preset | undefined {
	return PRESET_GROUPS.flatMap((group) => group.presets).find(
		(preset) => preset.id === id,
	);
}

/** Where `<host>` is in a base URL, to select it for typing. */
export function hostRange(url: string): [number, number] | null {
	const start = url.indexOf(HOST);
	return start < 0 ? null : [start, start + HOST.length];
}

/** What keeps a base URL from being sent, null for nothing; the server checks
    the rest. */
export function urlProblem(url: string): "missing" | "scheme" | "host" | null {
	const trimmed = url.trim();
	if (!trimmed) return "missing";
	if (!/^https?:\/\//i.test(trimmed)) return "scheme";
	if (trimmed.includes(HOST)) return "host";
	return null;
}

/** Whether two base URLs are on the same server (scheme, host and port), the
    only one the stored key is for. One still being typed counts as the same. */
export function isSameServer(before: string, after: string): boolean {
	try {
		return new URL(before).origin === new URL(after.trim()).origin;
	} catch {
		return true;
	}
}

/** "Key ••••abcd", "No key", or "Re-enter key" when the stored one was
    encrypted with a secret since replaced. */
export function keyLabel({
	key_last4,
	needs_key,
}: Pick<Provider, "key_last4" | "needs_key">): string {
	if (needs_key) return t("providers.reenterKey");
	if (key_last4 === null) return t("providers.noKey");
	return t("providers.key", { last4: `••••${key_last4}` });
}

/** Why a provider can't be deleted, naming the model settings that use it in
    the interface language. */
export function inUseMessage(
	usedBy: Provider["used_by"],
	language: string,
): string {
	const names = usedBy.map((kind) => t(`providers.setting.${kind}`));
	const settings = new Intl.ListFormat(language, { type: "conjunction" });
	return plural("providers.inUse", names.length, {
		settings: settings.format(names),
	});
}
