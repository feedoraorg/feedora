// SPDX-License-Identifier: AGPL-3.0-only

import { afterEach, expect, test, vi } from "vitest";
import { t } from "../lib/i18n";
import { showToast } from "../ui/toasts";
import { isInvented, stopInventedLinks } from "./links";

vi.mock("../ui/toasts", () => ({ showToast: vi.fn() }));
afterEach(() => vi.unstubAllGlobals());

test("the invented sites are those in .example", () => {
	vi.stubGlobal("location", { href: "https://demo.example.com/item/1" });
	expect(isInvented("https://northwindtech.example/articles/a")).toBe(true);
	expect(isInvented("https://feedora.org/")).toBe(false);
	expect(isInvented("/item/2")).toBe(false);
});

test("a link to an invented site opens nothing and says why", () => {
	const listeners: Record<string, (event: unknown) => void> = {};
	class FakeElement {
		href: string;
		constructor(href: string) {
			this.href = href;
		}
		closest() {
			return this;
		}
	}
	const open = vi.fn(() => "opened");
	const page = { open: open as unknown as (address: string) => unknown };
	vi.stubGlobal("Element", FakeElement);
	vi.stubGlobal("location", { href: "https://demo.example.com/" });
	vi.stubGlobal("window", page);
	vi.stubGlobal(
		"addEventListener",
		(type: string, listener: (event: unknown) => void) => {
			listeners[type] = listener;
		},
	);
	stopInventedLinks();
	const press = (type: string, href: string, button = 0) => {
		const preventDefault = vi.fn();
		listeners[type]?.({
			target: new FakeElement(href),
			button,
			preventDefault,
		});
		return preventDefault.mock.calls.length > 0;
	};
	expect(press("click", "https://orbitnotes.example/a")).toBe(true);
	expect(press("auxclick", "https://orbitnotes.example/a", 1)).toBe(true);
	expect(showToast).toHaveBeenCalledWith(t("demo.invented"));
	expect(press("auxclick", "https://orbitnotes.example/a", 2)).toBe(false);
	expect(press("click", "https://feedora.org/docs/")).toBe(false);
	expect(page.open("https://orbitnotes.example/a")).toBe(null);
	expect(open).not.toHaveBeenCalled();
	expect(page.open("https://feedora.org/")).toBe("opened");
	expect(showToast).toHaveBeenCalledTimes(3);
});
