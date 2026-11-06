// Field Core Web Vitals (architecture §14), loaded on demand once the first
// screen is idle: web-vitals reads the measurements the browser buffered since
// the page started.
import { type Metric, onCLS, onINP, onLCP } from "web-vitals";
import type { PageView } from "../../lib/apiTypes";

type Where = Pick<PageView, "page" | "device">;
type Name = "LCP" | "INP" | "CLS";

/** Collects a page view's metrics; `flush` sends those not sent yet in one
    beacon. Each metric is sent once: its value when the page is first hidden.
    A page restored from the back/forward cache is a new page view, whose
    metrics web-vitals reports under new ids. */
export function pageViewBatch(where: Where, send: (view: PageView) => void) {
	const pending = new Map<Name, Metric>();
	const sent = new Set<string>();
	return {
		add(metric: Metric) {
			const name = metric.name;
			if (name !== "LCP" && name !== "INP" && name !== "CLS") return;
			if (!sent.has(metric.id)) pending.set(name, metric);
		},
		flush() {
			if (pending.size === 0) return;
			const view: PageView = { ...where };
			for (const [name, metric] of pending) {
				view[name] = metric.value;
				sent.add(metric.id);
			}
			pending.clear();
			send(view);
		},
	};
}

/** Measures this page view and sends it each time the page is hidden, which
    is also how a closing page ends. */
export function reportVitals(where: Where) {
	const batch = pageViewBatch(where, (view) => {
		// A JSON Blob, as the route reads it; sendBeacon sends a plain string as
		// text/plain.
		const body = new Blob([JSON.stringify(view)], {
			type: "application/json",
		});
		navigator.sendBeacon("/api/vitals", body);
	});
	onLCP(batch.add);
	onINP(batch.add);
	onCLS(batch.add);
	// On window, after web-vitals' capturing listeners, which report what the
	// hidden page settles.
	addEventListener("visibilitychange", () => {
		if (document.visibilityState === "hidden") batch.flush();
	});
}
