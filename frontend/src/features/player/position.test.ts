// SPDX-License-Identifier: AGPL-3.0-only

import { afterEach, beforeEach, expect, test, vi } from "vitest";
import {
	clearPosition,
	onRate,
	readPosition,
	readRate,
	storePosition,
	storeRate,
	toSpeed,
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

test("the one speed is a tenth from 0.5 to 2, the nearest one, 1 otherwise", () => {
	expect(readRate()).toBe(1);
	stored.set("feedora.player.rate", "1.3");
	expect(readRate()).toBe(1.3);
	// A step of the older menu, between two tenths, goes to the nearest.
	stored.set("feedora.player.rate", "1.75");
	expect(readRate()).toBe(1.8);
	stored.set("feedora.player.rate", "0.2");
	expect(readRate()).toBe(0.5);
	stored.set("feedora.player.rate", "3");
	expect(readRate()).toBe(2);
	stored.set("feedora.player.rate", "fast");
	expect(readRate()).toBe(1);
	stored.set("feedora.player.rate", "0");
	expect(readRate()).toBe(1);
});

test("a speed is kept on its step", () => {
	expect(toSpeed(0.7000000000000001)).toBe(0.7);
	storeRate(1.1 + 0.1);
	expect(stored.get("feedora.player.rate")).toBe("1.2");
});

test("a stored speed tells whoever follows it, until it stops", () => {
	const heard: number[] = [];
	const stop = onRate(() => heard.push(readRate()));
	storeRate(1.7);
	expect(heard).toEqual([1.7]);
	stop();
	storeRate(2);
	expect(heard).toEqual([1.7]);
	expect(readRate()).toBe(2);
});

test("a digest's and an episode's positions are kept apart, whole seconds", () => {
	const digest = { kind: "digest", id: 7, part: 1 } as const;
	const second = { kind: "digest", id: 7, part: 2 } as const;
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
	// A digest's other parts each have their own.
	storePosition(second, 30);
	expect(stored.get("feedora.player.digest.7.2")).toBe("30");
	expect(readPosition(digest)).toBe(61);

	clearPosition(episode);
	expect(readPosition(episode)).toBe(0);
	expect(readPosition(digest)).toBe(61);
	// Anything but a positive number starts from the beginning.
	stored.set("feedora.player.digest.7", "soon");
	expect(readPosition(digest)).toBe(0);
});
