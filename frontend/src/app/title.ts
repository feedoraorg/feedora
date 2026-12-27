// SPDX-License-Identifier: AGPL-3.0-only

import { sourceName } from "../features/sources/sources";
import type {
	Category,
	SavedSearch,
	Source,
	Status,
	Topic,
} from "../lib/apiTypes";
import { t } from "../lib/i18n";
import type { Route } from "./router";

/** The name of the route's view, or null while it isn't known yet (a source
    before the sources load, More like this before its article's title, a
    trend before its name) or has none. */
export function viewName(
	route: Route,
	sources?: Source[],
	saved?: SavedSearch[],
	topics?: Topic[],
	similarTo?: string,
	categories?: Category[],
	trend?: string,
): string | null {
	switch (route.view) {
		case "source": {
			const source = sources?.find((source) => source.id === route.id);
			return source ? sourceName(source) : null;
		}
		case "saved":
			return saved?.find((search) => search.id === route.id)?.name ?? null;
		case "topic":
			return topics?.find((topic) => topic.id === route.id)?.name ?? null;
		case "category":
			return categories?.find(({ id }) => id === route.id)?.name ?? null;
		// The query, which the search box shows only in the sidebar.
		case "search": {
			const query = route.q.trim();
			return query ? t("view.searchFor", { query }) : t("view.search");
		}
		case "trend":
			return trend ?? null;
		case "similar":
			return similarTo === undefined
				? null
				: t("view.similar", { title: similarTo });
		default:
			return t(`view.${route.view}`);
	}
}

/** The unread count of the route's view; 0 for views without one. */
export function unreadCount(route: Route, status?: Status): number {
	if (!status) return 0;
	if (route.view === "stream") return status.unread.stream;
	if (route.view === "today") return status.unread.today;
	if (
		route.view === "source" ||
		route.view === "saved" ||
		route.view === "topic" ||
		route.view === "category" ||
		route.view === "trend"
	) {
		const counts =
			route.view === "source"
				? status.unread.sources
				: route.view === "saved"
					? status.unread.saved
					: route.view === "topic"
						? status.unread.topics
						: route.view === "trend"
							? status.unread.trends
							: status.unread.categories;
		return counts.find((s) => s.id === route.id)?.count ?? 0;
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
