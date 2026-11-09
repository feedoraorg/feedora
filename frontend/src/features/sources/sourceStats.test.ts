import { describe, expect, it } from "vitest";
import type { SourceStats } from "../../lib/apiTypes";
import {
	arrivedLabel,
	durationLabel,
	feedbackLabel,
	openedLabel,
	openedPercent,
	statsLine,
} from "./sourceStats";

const stats = (figures: Partial<SourceStats>): SourceStats => ({
	id: 1,
	arrived: 0,
	hidden: 0,
	opened: 0,
	read_seconds: 0,
	liked: 0,
	disliked: 0,
	starred: 0,
	...figures,
});

describe("arrivedLabel", () => {
	it("gives the count and the weekly rate", () => {
		expect(arrivedLabel(stats({ arrived: 84 }), "en")).toBe(
			"84 · about 20 a week",
		);
		expect(arrivedLabel(stats({ arrived: 2400 }), "en")).toBe(
			"2,400 · about 560 a week",
		);
	});

	it("says less than one a week below one", () => {
		expect(arrivedLabel(stats({ arrived: 2 }), "en")).toBe(
			"2 · less than 1 a week",
		);
	});

	it("gives no rate without arrivals", () => {
		expect(arrivedLabel(stats({}), "en")).toBe("0");
	});
});

describe("opened", () => {
	it("is a share of the articles not hidden", () => {
		const figures = stats({ arrived: 90, hidden: 6, opened: 23 });
		expect(openedPercent(figures)).toBe(27);
		expect(openedLabel(figures, "en")).toBe("23 · 27%");
	});

	it("has no share when everything was hidden", () => {
		const figures = stats({ arrived: 3, hidden: 3 });
		expect(openedPercent(figures)).toBe(0);
		expect(openedLabel(figures, "en")).toBe("0");
	});
});

describe("durationLabel", () => {
	it.each([
		[0, "0 min"],
		[20, "less than 1 min"],
		[40 * 60, "40 min"],
		[2 * 3600, "2 h"],
		[6000, "1 h 40 min"],
		// Rounded to the minute: 1 h 59 min 40 s is 2 h.
		[2 * 3600 - 20, "2 h"],
	])("%i seconds read as %s", (seconds, label) => {
		expect(durationLabel(seconds)).toBe(label);
	});
});

describe("statsLine", () => {
	it("sums up the figures for the System page", () => {
		const figures = stats({
			arrived: 84,
			opened: 23,
			read_seconds: 6000,
		});
		expect(statsLine(figures, "en")).toBe(
			"84 new · 27% opened · 1 h 40 min read in 30 days",
		);
	});

	it("says when nothing arrived", () => {
		expect(statsLine(stats({}), "en")).toBe("Nothing new in 30 days");
	});

	it("gives no opened share when filters hid every article", () => {
		expect(statsLine(stats({ arrived: 10, hidden: 10 }), "en")).toBe(
			"10 new, all hidden by filters, in 30 days",
		);
	});
});

describe("feedbackLabel", () => {
	it("gives the likes and dislikes", () => {
		expect(feedbackLabel(stats({ liked: 1200, disliked: 3 }), "en")).toBe(
			"1,200 / 3",
		);
	});
});
