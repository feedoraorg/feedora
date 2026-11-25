import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { onRate, readRate, storeRate } from "./position";

let stored: Map<string, string>;

beforeEach(() => {
	stored = new Map();
	vi.stubGlobal("localStorage", {
		getItem: (key: string) => stored.get(key) ?? null,
		setItem: (key: string, value: string) => stored.set(key, value),
	});
});

afterEach(() => {
	vi.unstubAllGlobals();
});

test("the one speed is one of the menu's steps, 1 otherwise", () => {
	expect(readRate()).toBe(1);
	stored.set("feedora.player.rate", "1.5");
	expect(readRate()).toBe(1.5);
	// A Listen speed set in Settings before (0.1 steps) isn't a step.
	stored.set("feedora.player.rate", "1.3");
	expect(readRate()).toBe(1);
	stored.set("feedora.player.rate", "fast");
	expect(readRate()).toBe(1);
});

test("a stored speed tells whoever follows it, until it stops", () => {
	const heard: number[] = [];
	const stop = onRate(() => heard.push(readRate()));
	storeRate(1.75);
	expect(heard).toEqual([1.75]);
	stop();
	storeRate(2);
	expect(heard).toEqual([1.75]);
	expect(readRate()).toBe(2);
});
