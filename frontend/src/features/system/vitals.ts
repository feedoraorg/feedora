import { CLSThresholds, INPThresholds, LCPThresholds } from "web-vitals";
import type { FieldVital } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";

export type Rating = "good" | "needsImprovement" | "poor";

const THRESHOLDS = {
	LCP: LCPThresholds,
	INP: INPThresholds,
	CLS: CLSThresholds,
};

/** Google's rating of a 75th percentile: good up to the first threshold,
    poor above the second. */
export function rating({ metric, p75 }: FieldVital): Rating {
	const [good, poor] = THRESHOLDS[metric];
	if (p75 <= good) return "good";
	return p75 <= poor ? "needsImprovement" : "poor";
}

const ORDER: Rating[] = ["good", "needsImprovement", "poor"];

/** The worst rating of a device's metrics. */
export function overallRating(vitals: FieldVital[]): Rating {
	return vitals
		.map(rating)
		.reduce(
			(worst, r) => (ORDER.indexOf(r) > ORDER.indexOf(worst) ? r : worst),
			"good",
		);
}

/** LCP in seconds, INP in milliseconds and CLS unitless, as Google shows them. */
export function formatVital({ metric, p75 }: FieldVital, locale: string) {
	const number = (value: number, digits: number) =>
		value.toLocaleString(locale, {
			minimumFractionDigits: digits,
			maximumFractionDigits: digits,
		});
	if (metric === "LCP")
		return t("system.seconds", { value: number(p75 / 1000, 1) });
	if (metric === "INP")
		return t("system.milliseconds", { value: number(p75, 0) });
	return number(p75, 2);
}
