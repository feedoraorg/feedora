// SPDX-License-Identifier: AGPL-3.0-only

import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../app/router", () => ({ navigate: vi.fn() }));

const { navigate } = await import("../../app/router");
const { forgetStep, openStep, stepFocus, stepOf } = await import("./step");

const ROUTE = { view: "stream", itemId: 1 } as const;
const BOTH = { previous: true, next: true };

describe("openStep", () => {
	beforeEach(() => {
		forgetStep(2);
		forgetStep(3);
	});

	it("replaces the open article, so Back still closes the reader", () => {
		openStep(ROUTE, 2, "next", { focus: true });
		expect(navigate).toHaveBeenLastCalledWith(
			{ view: "stream", itemId: 2 },
			{ replace: true },
		);
		expect(stepOf(2)).toBe("next");
		expect(stepOf(3)).toBeNull();
	});

	it("focuses the pressed control, or the other one at the list's end", () => {
		openStep(ROUTE, 2, "next", { focus: true });
		expect(stepFocus(2, BOTH)).toBe("next");
		expect(stepFocus(2, { previous: true, next: false })).toBe("previous");
		expect(stepFocus(3, BOTH)).toBeNull();
	});

	it("focuses nothing after a pull", () => {
		openStep(ROUTE, 2, "previous", { focus: false });
		expect(stepOf(2)).toBe("previous");
		expect(stepFocus(2, BOTH)).toBeNull();
	});

	it("is forgotten once the article has loaded", () => {
		openStep(ROUTE, 2, "next", { focus: true });
		forgetStep(2);
		expect(stepOf(2)).toBeNull();
		expect(stepFocus(2, BOTH)).toBeNull();
	});
});
