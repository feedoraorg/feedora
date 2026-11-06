import { expect, test } from "vitest";
import type { Metric } from "web-vitals";
import type { PageView } from "../../lib/apiTypes";
import { pageViewBatch } from "./report";

function metric(name: Metric["name"], value: number, id = `v-${name}`) {
	return { name, value, id } as Metric;
}

function batch() {
	const sent: PageView[] = [];
	const views = pageViewBatch({ page: "list", device: "phone" }, (view) =>
		sent.push(view),
	);
	return { views, sent };
}

test("sends the metrics measured so far in one beacon, nothing when none", () => {
	const { views, sent } = batch();
	views.flush();
	views.add(metric("LCP", 900));
	views.add(metric("FCP", 300));
	views.add(metric("CLS", 0));
	views.add(metric("CLS", 0.02));
	views.flush();
	expect(sent).toEqual([
		{ page: "list", device: "phone", LCP: 900, CLS: 0.02 },
	]);
});

test("sends each metric of a page view once, a later one with the next beacon", () => {
	const { views, sent } = batch();
	views.add(metric("LCP", 900));
	views.add(metric("INP", 40));
	views.flush();
	// Back on the page, which web-vitals reports again when hidden.
	views.add(metric("INP", 120));
	views.flush();
	expect(sent).toHaveLength(1);
	// A metric first measured after the first hide.
	views.add(metric("CLS", 0.01));
	views.flush();
	expect(sent[1]).toEqual({ page: "list", device: "phone", CLS: 0.01 });
});

test("a page restored from the back/forward cache is a new page view", () => {
	const { views, sent } = batch();
	views.add(metric("LCP", 900));
	views.flush();
	views.add(metric("LCP", 15, "v-LCP-restored"));
	views.flush();
	expect(sent.map((view) => view.LCP)).toEqual([900, 15]);
});
