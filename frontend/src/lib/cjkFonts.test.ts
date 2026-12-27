// SPDX-License-Identifier: AGPL-3.0-only

import { afterEach, describe, expect, test, vi } from "vitest";
import {
	CJK_FONTS_KEY,
	cjkLanguage,
	loadCjkFonts,
	loadRememberedCjkFonts,
} from "./cjkFonts";

describe("cjkLanguage", () => {
	test("is null for text without CJK characters", () => {
		expect(cjkLanguage("Le noyau Linux 6.18", "fr")).toBeNull();
		expect(cjkLanguage("مرحبا بالعالم")).toBeNull();
		// CJK punctuation alone needs no CJK font file.
		expect(cjkLanguage("「」、。", "ja")).toBeNull();
		// Declared Japanese, but the text has no Japanese in it.
		expect(cjkLanguage("A title in English", "ja")).toBeNull();
	});

	test("takes the declared language first", () => {
		expect(cjkLanguage("東京", "ja")).toBe("ja");
		expect(cjkLanguage("東京", "ja-JP")).toBe("ja");
		expect(cjkLanguage("漢字", "ko")).toBe("ko");
		expect(cjkLanguage("中国", "zh")).toBe("zh-Hans");
		expect(cjkLanguage("中国", "zh-CN")).toBe("zh-Hans");
		expect(cjkLanguage("中國", "zh-TW")).toBe("zh-Hant");
		expect(cjkLanguage("中國", "zh-HK")).toBe("zh-Hant");
		expect(cjkLanguage("中國", "zh-Hant")).toBe("zh-Hant");
		expect(cjkLanguage("中國", "yue")).toBe("zh-Hant");
		// Kana in a declared Chinese text stays Chinese.
		expect(cjkLanguage("中国のアニメ", "zh")).toBe("zh-Hans");
	});

	test("falls back on the text for other or broken declarations", () => {
		expect(cjkLanguage("東京で会議が開かれた", "en")).toBe("ja");
		expect(cjkLanguage("東京で会議", "not a tag")).toBe("ja");
		expect(cjkLanguage("東京で会議", "")).toBe("ja");
	});

	test("reads kana as Japanese, hangul as Korean, Han alone as Chinese", () => {
		expect(cjkLanguage("ひらがな")).toBe("ja");
		expect(cjkLanguage("カタカナ")).toBe("ja");
		expect(cjkLanguage("ｶﾀｶﾅ")).toBe("ja");
		expect(cjkLanguage("東京で会議が開かれた")).toBe("ja");
		expect(cjkLanguage("서울에서 회의")).toBe("ko");
		expect(cjkLanguage("韓國語 한국어")).toBe("ko");
		expect(cjkLanguage("北京召开会议")).toBe("zh-Hans");
		expect(cjkLanguage("Rust 编译器 1.90")).toBe("zh-Hans");
	});
});

describe("loading", () => {
	afterEach(() => {
		vi.unstubAllGlobals();
	});

	function stubStorage(initial: Record<string, string> = {}) {
		const items = new Map(Object.entries(initial));
		vi.stubGlobal("localStorage", {
			getItem: (key: string) => items.get(key) ?? null,
			setItem: (key: string, value: string) => items.set(key, value),
		});
		return items;
	}

	test("remembers a loaded language on this device", async () => {
		const items = stubStorage();
		loadCjkFonts("ja");
		await vi.waitFor(() => expect(items.get(CJK_FONTS_KEY)).toBe('["ja"]'));
		loadCjkFonts("ko");
		await vi.waitFor(() =>
			expect(items.get(CJK_FONTS_KEY)).toBe('["ja","ko"]'),
		);
	});

	test("loads the remembered languages, ignoring unknown entries", async () => {
		const items = stubStorage({
			[CJK_FONTS_KEY]: '["zh-Hant","fr","toString"]',
		});
		loadRememberedCjkFonts();
		// With the languages the test above loaded.
		await vi.waitFor(() =>
			expect(items.get(CJK_FONTS_KEY)).toBe('["ja","ko","zh-Hant"]'),
		);
	});

	test("ignores a broken or missing remembered value", () => {
		stubStorage({ [CJK_FONTS_KEY]: "{" });
		expect(() => loadRememberedCjkFonts()).not.toThrow();
		stubStorage({ [CJK_FONTS_KEY]: '"ja"' });
		expect(() => loadRememberedCjkFonts()).not.toThrow();
		vi.stubGlobal("localStorage", {
			getItem: () => {
				throw new Error("storage is off");
			},
		});
		expect(() => loadRememberedCjkFonts()).not.toThrow();
	});
});
