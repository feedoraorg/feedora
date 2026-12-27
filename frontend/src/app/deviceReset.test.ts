// SPDX-License-Identifier: AGPL-3.0-only

import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { followSettingsReset, forgetDeviceChoices } from "./deviceReset";

// A storage whose keys are its own properties, as the browser's are.
class FakeStorage {
	[key: string]: unknown;
	getItem(key: string): string | null {
		return Object.hasOwn(this, key) ? String(this[key]) : null;
	}
	setItem(key: string, value: string) {
		this[key] = value;
	}
	removeItem(key: string) {
		delete this[key];
	}
}

let stored: FakeStorage;

beforeEach(() => {
	stored = new FakeStorage();
	vi.stubGlobal("localStorage", stored);
});

afterEach(() => {
	vi.unstubAllGlobals();
});

function keep(...entries: [string, string][]) {
	for (const [key, value] of entries) stored.setItem(key, value);
}

test("forgets this device's choices and keeps positions, copies and caches", () => {
	keep(
		["feedora.appearance", '{"theme":"dark","reader_size":"l"}'],
		["feedora.compact", "1"],
		["feedora.filter.stream", "all"],
		["feedora.player.rate", "1.5"],
		["feedora.listen.voices", "{}"],
		["feedora.player.digest.12", "300"],
		["feedora.player.episode.https://example.com/a.mp3", "60"],
		["feedora.language", "fr"],
		["feedora.locale", "{}"],
		["feedora.cjkFonts", "[]"],
		["elsewhere", "kept"],
	);
	expect(forgetDeviceChoices()).toBe(true);
	expect(Object.keys(stored).sort()).toEqual([
		"elsewhere",
		"feedora.cjkFonts",
		"feedora.language",
		"feedora.locale",
		"feedora.player.digest.12",
		"feedora.player.episode.https://example.com/a.mp3",
	]);
	expect(forgetDeviceChoices()).toBe(false);
});

test("a reset not yet followed forgets the choices once", () => {
	keep(["feedora.compact", "1"]);
	expect(followSettingsReset("2026-12-07T12:00:00Z")).toBe(true);
	expect(stored.getItem("feedora.compact")).toBeNull();
	expect(stored.getItem("feedora.resetAt")).toBe("2026-12-07T12:00:00Z");

	// Chosen again after it: kept until the next reset.
	keep(["feedora.compact", "1"]);
	expect(followSettingsReset("2026-12-07T12:00:00Z")).toBe(false);
	expect(stored.getItem("feedora.compact")).toBe("1");
	expect(followSettingsReset("2026-12-08T09:00:00Z")).toBe(true);
	expect(stored.getItem("feedora.compact")).toBeNull();
});

test("no reset, or nothing to forget, needs no reload", () => {
	keep(["feedora.compact", "1"]);
	expect(followSettingsReset(null)).toBe(false);
	expect(stored.getItem("feedora.compact")).toBe("1");
	stored.removeItem("feedora.compact");
	expect(followSettingsReset("2026-12-07T12:00:00Z")).toBe(false);
	expect(stored.getItem("feedora.resetAt")).toBe("2026-12-07T12:00:00Z");
});

test("blocked storage forgets nothing", () => {
	vi.stubGlobal("localStorage", {
		getItem: () => {
			throw new DOMException("blocked", "SecurityError");
		},
	});
	expect(followSettingsReset("2026-12-07T12:00:00Z")).toBe(false);
});
