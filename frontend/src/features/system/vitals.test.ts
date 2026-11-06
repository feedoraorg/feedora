import { expect, test } from "vitest";
import type { FieldVital } from "../../lib/apiTypes";
import { formatVital, overallRating, rating } from "./vitals";

const vital = (metric: FieldVital["metric"], p75: number): FieldVital => ({
	metric,
	device: "phone",
	p75,
});

test("rates a 75th percentile by Google's thresholds", () => {
	const ratings = [
		vital("LCP", 2500),
		vital("LCP", 2501),
		vital("LCP", 4001),
		vital("INP", 200),
		vital("INP", 500),
		vital("INP", 501),
		vital("CLS", 0.1),
		vital("CLS", 0.25),
		vital("CLS", 0.26),
	].map(rating);
	expect(ratings).toEqual([
		"good",
		"needsImprovement",
		"poor",
		"good",
		"needsImprovement",
		"poor",
		"good",
		"needsImprovement",
		"poor",
	]);
});

test("shows LCP in seconds, INP in milliseconds and CLS unitless", () => {
	expect(formatVital(vital("LCP", 1234), "en")).toBe("1.2 s");
	expect(formatVital(vital("INP", 1234.4), "en")).toBe("1,234 ms");
	expect(formatVital(vital("CLS", 0.006), "en")).toBe("0.01");
	expect(formatVital(vital("CLS", 0), "fr")).toBe("0,00");
});

test("a device is rated by its worst metric", () => {
	expect(overallRating([vital("LCP", 900), vital("CLS", 0)])).toBe("good");
	expect(
		overallRating([vital("LCP", 3000), vital("INP", 600), vital("CLS", 0)]),
	).toBe("poor");
	expect(overallRating([vital("LCP", 900), vital("INP", 300)])).toBe(
		"needsImprovement",
	);
});
