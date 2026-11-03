import type { Source, Status } from "../lib/apiTypes";
import { t } from "../lib/i18n";
import type { Route } from "./router";

/** The name of the route's view, or null while it isn't known yet (a source
    before the sources load) or has none. */
export function viewName(route: Route, sources?: Source[]): string | null {
	switch (route.view) {
		case "source":
			return sources?.find((source) => source.id === route.id)?.title ?? null;
		// Topics arrive in v0.3.
		case "topic":
			return null;
		default:
			return t(`view.${route.view}`);
	}
}

/** The unread count of the route's view; 0 for views without one. */
export function unreadCount(route: Route, status?: Status): number {
	if (!status) return 0;
	if (route.view === "stream") return status.unread.stream;
	if (route.view === "source") {
		return status.unread.sources.find((s) => s.id === route.id)?.count ?? 0;
	}
	return 0;
}

/** The browser tab's title: "(12) Stream · Feedora", the count hidden at 0. */
export function documentTitle(name: string | null, count: number): string {
	if (name === null) return t("app.name");
	return count > 0
		? t("title.counted", { count, name })
		: t("title.named", { name });
}
