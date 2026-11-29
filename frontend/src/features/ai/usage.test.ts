import { expect, test } from "vitest";
import { setCatalog } from "../../lib/i18n";
import fr from "../../locales/fr.json";
import { costLabel, formatUsd, kindName, monthName, monthTotal } from "./usage";

const NBSP = " ";
const NNBSP = " ";

test("money is in USD with a plain $, the regional format and cents", () => {
	expect(formatUsd(0.51, "en-US")).toBe("$0.51");
	expect(formatUsd(12.5, "en-US")).toBe("$12.50");
	expect(formatUsd(0, "en-US")).toBe("$0.00");
	expect(formatUsd(0.00213, "en-US")).toBe("less than $0.01");
	expect(formatUsd(0.0099, "en-US")).toBe("less than $0.01");
	expect(formatUsd(0.01, "en-US")).toBe("$0.01");
	expect(formatUsd(1234.5, "fr-FR")).toBe(`1${NNBSP}234,50${NBSP}$`);
	// Never "US$" or "$US", whatever the region.
	expect(formatUsd(0.05, "en-GB")).toBe("$0.05");
	expect(formatUsd(0.05, "en-CA")).toBe("$0.05");
	expect(formatUsd(0.05, "fr-CA")).toBe(`0,05${NBSP}$`);
});

test("a cost is unknown without any price, a lower bound with some", () => {
	const calls = { calls: 3, uncosted_calls: 0 };
	expect(costLabel({ ...calls, cost: 0.25 }, "en-US")).toBe("$0.25");
	expect(costLabel({ ...calls, cost: null, uncosted_calls: 3 }, "en-US")).toBe(
		"unknown",
	);
	expect(costLabel({ ...calls, cost: 0.25, uncosted_calls: 1 }, "en-US")).toBe(
		"at least $0.25",
	);
	// No calls cost nothing, priced or not.
	expect(costLabel({ calls: 0, cost: null, uncosted_calls: 0 }, "en-US")).toBe(
		"$0.00",
	);
	// "At least" a part below one cent says nothing.
	expect(costLabel({ ...calls, cost: 0.004, uncosted_calls: 1 }, "en-US")).toBe(
		"unknown",
	);
	setCatalog("fr", fr);
	try {
		expect(
			costLabel({ ...calls, cost: 0.25, uncosted_calls: 1 }, "fr-FR"),
		).toBe(`au moins 0,25${NBSP}$`);
		expect(formatUsd(0.00213, "fr-FR")).toBe(`moins de 0,01${NBSP}$`);
	} finally {
		setCatalog("en", {});
	}
});

test("months are named in the interface's language", () => {
	expect(monthName("2026-11", "en-US")).toBe("November 2026");
	expect(monthName("2027-01", "fr-FR")).toBe("janvier 2027");
});

test("the rows are named as the model settings", () => {
	expect(kindName("text")).toBe("Text generation");
	expect(kindName("chat")).toBe("Chat");
	expect(kindName("speech")).toBe("Speech");
});

test("the total adds every model setting, its cost from the priced ones", () => {
	const row = (
		kind: "text" | "chat",
		cost: number | null,
		uncosted: number,
	) => ({
		kind,
		calls: 2,
		tokens_in: 100,
		tokens_out: 10,
		cost,
		uncosted_calls: uncosted,
	});
	expect(
		monthTotal({
			month: "2026-11",
			models: [row("text", 0.5, 0), row("chat", null, 2)],
		}),
	).toEqual({
		calls: 4,
		tokens_in: 200,
		tokens_out: 20,
		cost: 0.5,
		uncosted_calls: 2,
	});
	expect(
		monthTotal({ month: "2026-11", models: [row("chat", null, 2)] }).cost,
	).toBeNull();
});
