import { afterEach, beforeEach, expect, test, vi } from "vitest";
import {
	PICKED,
	STREAM,
	scopeLabel,
	storeChoice,
	storedChoice,
	TODAY,
} from "./digests";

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

test("From is remembered on the device, the Stream when it can't be", () => {
	expect(storedChoice()).toEqual(STREAM);
	for (const choice of [TODAY, PICKED, { view: "topic", id: 3 } as const]) {
		storeChoice(choice);
		expect(storedChoice()).toEqual(choice);
	}
	stored.set("feedora.digest.form", '{"view":"topic","id":0}');
	expect(storedChoice()).toEqual(STREAM);
	stored.set("feedora.digest.form", '{"view":"nope"}');
	expect(storedChoice()).toEqual(STREAM);
});

test("a digest is named after its scope, as it was when written", () => {
	const scope = (view: "stream" | "today" | "picked" | "topic", name = "") => ({
		scope: { view, id: null, name },
	});
	expect(scopeLabel(scope("stream"))).toBe("Stream (all sources)");
	expect(scopeLabel(scope("today"))).toBe("Today");
	expect(scopeLabel(scope("picked"))).toBe("Picked");
	expect(scopeLabel(scope("topic", "Lois"))).toBe("Lois");
});
