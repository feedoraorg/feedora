import type { Route } from "../../app/router";
import type { PageView } from "../../lib/apiTypes";

/** The layout a page view loads in, as the CSS breakpoints have it. */
export const PHONE = "(width < 768px)";

/** The page type of a route's page views; null for sign-in, setup and an
    unknown path, which aren't measured: they can't send without a session. */
export function pageOf(route: Route): PageView["page"] | null {
	if ("itemId" in route) {
		if (route.itemId !== null) return "article";
		return route.view === "search" ? "search" : "list";
	}
	if (
		route.view === "settings" ||
		route.view === "system" ||
		route.view === "audio"
	) {
		return route.view;
	}
	return null;
}
