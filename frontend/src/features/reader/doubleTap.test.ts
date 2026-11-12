import { describe, expect, it } from "vitest";
import { isDoubleTap, isTap, NEAR, stepOfTap } from "./doubleTap";
import { DOUBLE_TAP_GAP } from "./step";

const at = (x: number, y: number, time: number) => ({ x, y, at: time });

describe("isTap", () => {
	it("takes a short touch that hardly moves", () => {
		expect(isTap(at(100, 100, 0), at(104, 103, 120))).toBe(true);
	});

	it("leaves out a drag and a long press", () => {
		expect(isTap(at(100, 100, 0), at(100, 140, 120))).toBe(false);
		expect(isTap(at(100, 100, 0), at(100, 100, 600))).toBe(false);
	});
});

describe("isDoubleTap", () => {
	const first = { ...at(100, 200, 0), up: 80 };

	it("takes a second tap soon after and close by", () => {
		expect(isDoubleTap(first, at(110, 205, 80 + DOUBLE_TAP_GAP))).toBe(true);
	});

	it("needs a tap before it", () => {
		expect(isDoubleTap(null, at(100, 200, 100))).toBe(false);
	});

	it("leaves out a tap that comes late or lands away", () => {
		expect(isDoubleTap(first, at(100, 200, 81 + DOUBLE_TAP_GAP))).toBe(false);
		expect(isDoubleTap(first, at(100 + NEAR + 1, 200, 150))).toBe(false);
	});
});

describe("stepOfTap", () => {
	it("goes back on the left half and on on the right one", () => {
		expect(stepOfTap(10, 0, 400)).toBe("previous");
		expect(stepOfTap(199, 0, 400)).toBe("previous");
		expect(stepOfTap(200, 0, 400)).toBe("next");
		expect(stepOfTap(390, 0, 400)).toBe("next");
	});

	it("measures from the pane's left edge", () => {
		expect(stepOfTap(450, 300, 400)).toBe("previous");
		expect(stepOfTap(550, 300, 400)).toBe("next");
	});
});
