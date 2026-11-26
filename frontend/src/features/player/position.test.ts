import { afterEach, beforeEach, expect, test, vi } from "vitest";
import {
	clearPosition,
	onRate,
	readPosition,
	readRate,
	storePosition,
	storeRate,
} from "./position";

let stored: Map<string, string>;

beforeEach(() => {
	stored = new Map();
	vi.stubGlobal("localStorage", {
		getItem: (key: string) => stored.get(key) ?? null,
		setItem: (key: string, value: string) => stored.set(key, value),
		removeItem: (key: string) => stored.delete(key),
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

test("a digest's and an episode's positions are kept apart, whole seconds", () => {
	const digest = { kind: "digest", id: 7 } as const;
	const episode = {
		kind: "episode",
		url: "https://cdn.example.com/7",
	} as const;
	storePosition(digest, 61.8);
	storePosition(episode, 125.2);
	expect(stored.get("feedora.player.digest.7")).toBe("61");
	expect(stored.get("feedora.player.episode.https://cdn.example.com/7")).toBe(
		"125",
	);
	expect(readPosition(digest)).toBe(61);
	expect(readPosition(episode)).toBe(125);

	clearPosition(episode);
	expect(readPosition(episode)).toBe(0);
	expect(readPosition(digest)).toBe(61);
	// Anything but a positive number starts from the beginning.
	stored.set("feedora.player.digest.7", "soon");
	expect(readPosition(digest)).toBe(0);
});
