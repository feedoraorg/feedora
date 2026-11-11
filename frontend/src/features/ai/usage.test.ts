import { expect, test } from "vitest";
import { setCatalog } from "../../lib/i18n";
import fr from "../../locales/fr.json";
import { costLabel, formatUsd, monthName, monthTotal } from "./usage";

const NBSP = " ";
const NNBSP = " ";

test("money is in USD with the regional format, small amounts to two digits", () => {
	expect(formatUsd(0.51, "en-US")).toBe("$0.51");
	expect(formatUsd(12.5, "en-US")).toBe("$12.50");
	expect(formatUsd(0, "en-US")).toBe("$0.00");
	expect(formatUsd(0.00213, "en-US")).toBe("$0.0021");
	expect(formatUsd(1234.5, "fr-FR")).toBe(`1${NNBSP}234,50${NBSP}$US`);
	expect(formatUsd(0.00213, "fr-FR")).toBe(`0,0021${NBSP}$US`);
});

test("a cost is unknown without any price, a lower bound with some", () => {
	const calls = { calls: 3, uncosted_calls: 0 };
	expect(costLabel({ ...calls, cost: 0.25 }, "en-US")).toBe("$0.25");
	expect(costLabel({ ...calls, cost: null, uncosted_calls: 3 }, "en-US")).toBe(
		"Unknown",
	);
	expect(costLabel({ ...calls, cost: 0.25, uncosted_calls: 1 }, "en-US")).toBe(
		"At least $0.25",
	);
	// No calls cost nothing, priced or not.
	expect(costLabel({ calls: 0, cost: null, uncosted_calls: 0 }, "en-US")).toBe(
		"$0.00",
	);
	setCatalog("fr", fr);
	try {
		expect(
			costLabel({ ...calls, cost: 0.25, uncosted_calls: 1 }, "fr-FR"),
		).toBe(`Au moins 0,25${NBSP}$US`);
	} finally {
		setCatalog("en", {});
	}
});

test("months are named in the interface's language", () => {
	expect(monthName("2026-11", "en-US")).toBe("November 2026");
	expect(monthName("2027-01", "fr-FR")).toBe("janvier 2027");
});

test("the total adds every task, its cost from the priced ones", () => {
	const row = (task: string, cost: number | null, uncosted: number) => ({
		task,
		calls: 2,
		tokens_in: 100,
		tokens_out: 10,
		cost,
		uncosted_calls: uncosted,
	});
	expect(
		monthTotal({
			month: "2026-11",
			tasks: [row("summary", 0.5, 0), row("chat", null, 2), row("x", 0.25, 1)],
		}),
	).toEqual({
		task: "total",
		calls: 6,
		tokens_in: 300,
		tokens_out: 30,
		cost: 0.75,
		uncosted_calls: 3,
	});
	expect(
		monthTotal({ month: "2026-11", tasks: [row("chat", null, 2)] }).cost,
	).toBeNull();
});
