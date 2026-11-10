import { expect, test } from "vitest";
import { setCatalog } from "../../lib/i18n";
import fr from "../../locales/fr.json";
import { inUseMessage, keyLabel } from "./providers";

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
