// SPDX-License-Identifier: AGPL-3.0-only

import { afterEach, expect, test, vi } from "vitest";
import { LOCALE_KEY, storedLocale } from "./locale";

afterEach(() => {
	vi.unstubAllGlobals();
});

function storingLocale(value: string | null) {
	vi.stubGlobal("localStorage", {
		getItem: (key: string) => (key === LOCALE_KEY ? value : null),
	});
}

test("reads the regional and time format this device last saw", () => {
	storingLocale('{"region":"GB","hour_cycle":"h12"}');
	expect(storedLocale()).toEqual({ region: "GB", hour_cycle: "h12" });
	storingLocale('{"region":"auto","hour_cycle":"auto"}');
	expect(storedLocale()).toEqual({ region: "auto", hour_cycle: "auto" });
});

test("ignores a missing or invalid stored regional and time format", () => {
	for (const value of [
		null,
		"not json",
		'{"region":"gb","hour_cycle":"h12"}',
		'{"region":"GBR","hour_cycle":"h12"}',
		'{"region":"GB","hour_cycle":"h24"}',
		'{"region":"GB"}',
	]) {
		storingLocale(value);
		expect(storedLocale(), String(value)).toBeNull();
	}
});
