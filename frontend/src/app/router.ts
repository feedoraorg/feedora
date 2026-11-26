import {
	useCallback,
	useEffect,
	useMemo,
	useRef,
	useState,
	useSyncExternalStore,
} from "react";

/** Views that list articles; an open article appends `/item/:id` to their path. */
export type ListRoute = { itemId: number | null } & (
	| { view: "stream" }
	| { view: "source"; id: number }
	| { view: "saved"; id: number }
	| { view: "topic"; id: number }
	| { view: "starred" }
	| { view: "search"; q: string }
	/** More like this: the articles nearest article `id`. */
	| { view: "similar"; id: number }
);

export type Route =
	| ListRoute
	| { view: "settings"; section: string }
	/** `next`: the app URL to return to after signing in. */
	| { view: "login"; next: string }
	/** `url`: the http(s) address shared or pasted, or null for none. */
	| { view: "save"; url: string | null }
	/** Signing in to a site in the signed-in browser; `url`: the address to
	    open, or null to show the sign-in already open. */
	| { view: "signIn"; url: string | null }
	/** The digests, or digest `id`. */
	| { view: "digests"; id: number | null }
	| { view: "system" | "setup" | "notFound" };

const pages = ["system", "setup"] as const;

export function parseRoute(url: string): Route {
	const { pathname, searchParams, hash } = new URL(url, "http://localhost");
	const [, base = "", item] =
		pathname.match(/^(.*?)(?:\/item\/(\d+))?\/?$/) ?? [];
	const [, view = "", id] = base.match(/^\/([a-z]+)(?:\/(\d+))?$/) ?? [];
	if ([id, item].some((n) => n && !Number.isSafeInteger(Number(n))))
		return { view: "notFound" };
	const itemId = item ? Number(item) : null;
	if (base === "") return { view: "stream", itemId };
	if (
		(view === "source" ||
			view === "saved" ||
			view === "topic" ||
			view === "similar") &&
		id
	)
		return { view, id: Number(id), itemId };
	if (view === "digests" && !item) return { view, id: id ? Number(id) : null };
	if (id) return { view: "notFound" };
	if (view === "starred") return { view, itemId };
	if (view === "search")
		return { view, q: searchParams.get("q") ?? "", itemId };
	// Settings sections are fixed slugs, so the hash needs no decoding.
	if (view === "settings" && !item) return { view, section: hash.slice(1) };
	if (view === "login" && !item)
		return { view, next: returnUrl(searchParams.get("next") ?? "/") };
	if (view === "save" && !item)
		return {
			view,
			url: sharedUrl(searchParams.get("url"), searchParams.get("text")),
		};
	if (pathname === "/sign-in")
		return { view: "signIn", url: searchParams.get("url")?.trim() || null };
	const page = pages.find((name) => name === view);
	return page && !item ? { view: page } : { view: "notFound" };
}

export function routeUrl(route: Route): string {
	if (route.view === "settings")
		return route.section ? `/settings#${route.section}` : "/settings";
	if (route.view === "login")
		return route.next === "/"
			? "/login"
			: `/login?${new URLSearchParams({ next: route.next })}`;
	if (route.view === "save")
		return route.url === null
			? "/save"
			: `/save?${new URLSearchParams({ url: route.url })}`;
	if (route.view === "signIn")
		return route.url === null
			? "/sign-in"
			: `/sign-in?${new URLSearchParams({ url: route.url })}`;
	if (route.view === "digests") {
		return route.id === null ? "/digests" : `/digests/${route.id}`;
	}
	if (!("itemId" in route))
		return route.view === "notFound" ? "/" : `/${route.view}`;
	const base =
		route.view === "stream"
			? ""
			: "id" in route
				? `/${route.view}/${route.id}`
				: `/${route.view}`;
	const item = route.itemId === null ? "" : `/item/${route.itemId}`;
	const path = `${base}${item}` || "/";
	return route.view === "search"
		? `${path}?${new URLSearchParams({ q: route.q })}`
		: path;
}

/** `url` as the app URL of the page it opens: never another site, and never
    sign-in or setup, which would only lead back there. */
export function returnUrl(url: string): string {
	const route = parseRoute(url);
	return route.view === "login" || route.view === "setup"
		? "/"
		: routeUrl(route);
}

// In shared text, punctuation that ends a sentence after a link isn't part of
// it.
const URL_IN_TEXT = /https?:\/\/[^\s<>"]+?(?=[.,;:!?)\]'"]*(?:\s|$))/i;

/** The address a share or the bookmarklet sent: `url` when it is an http(s)
    URL, else the first one in `text`, where Android apps often put the link. */
export function sharedUrl(url: string | null, text: string | null) {
	const given = url?.trim() ?? "";
	if (/^https?:\/\/\S+$/i.test(given)) return given;
	return text?.match(URL_IN_TEXT)?.[0] ?? null;
}

const listeners = new Set<() => void>();

function subscribe(listener: () => void) {
	listeners.add(listener);
	addEventListener("popstate", listener);
	return () => {
		listeners.delete(listener);
		removeEventListener("popstate", listener);
	};
}

// Marks the history entries the app added, which Back can return from to the
// app's previous page.
const IN_APP = { inApp: true } as const;

/** Opens `route`; going to the current URL replaces it, so Back never repeats
    it. Leaving from an open overlay takes the entry it added (see
    useBackClosable), so Back returns to the page under it, not to an
    overlay that is gone, unless the overlay reopens there. */
export function navigate(route: Route, { replace = false } = {}) {
	const url = routeUrl(route);
	const current = location.pathname + location.search + location.hash;
	if (url === current) history.replaceState(history.state, "", url);
	else if (replace) {
		// Another page in its place: an overlay entry is no longer its own.
		const { overlay: _, reopen: __, ...state } = history.state ?? {};
		history.replaceState(state, "", url);
	} else if (history.state?.overlay && !history.state.reopen)
		history.replaceState(IN_APP, "", url);
	else history.pushState(IN_APP, "", url);
	for (const listener of listeners) listener();
}

/** Goes back to the app's previous page, or opens `fallback` in place of the
    current one when the app was opened on it, as from a link. */
export function goBack(fallback: Route) {
	if (history.state?.inApp === true) history.back();
	else navigate(fallback, { replace: true });
}

/** Keeps how far the page is scrolled on its history entry, before a link
    leaves it, for keptScroll() to find on coming Back. */
export function keepScroll(top: number) {
	history.replaceState({ ...history.state, top }, "");
}

/** The scroll kept on the current history entry, 0 on a new one. */
export function keptScroll(): number {
	return typeof history.state?.top === "number" ? history.state.top : 0;
}

/** Opens an app URL, as links do through React Aria's RouterProvider. */
export function openUrl(href: string) {
	navigate(parseRoute(href));
}

/** The current route; re-renders on navigate() and on Back and Forward. */
export function useRoute(): Route {
	const url = useSyncExternalStore(subscribe, () => location.href);
	return useMemo(() => parseRoute(url), [url]);
}

/** The open state of an overlay that Back closes, as phone apps do: opening
    it adds a history entry on the same URL, and closing it any other way goes
    back over that entry, so Forward never reopens it. The entry is added by
    the call that opens it, not by an effect, so StrictMode adds none.
    With a `name`, the entry is kept when a link leaves the page, and the
    overlay opens again when the page mounts on it, as on coming Back or a
    reload, taking that entry as its own. */
export function useBackClosable(name?: string) {
	const [reopened] = useState<string | null>(() =>
		name !== undefined && history.state?.reopen === name
			? history.state.overlay
			: null,
	);
	const [isOpen, setIsOpen] = useState(reopened !== null);
	// Marks this overlay's entry, so that an entry left by a reload or by
	// leaving the page with it open never counts as it, unless it reopens.
	const entry = useRef(reopened ?? "");
	const closing = useRef(false);
	useEffect(() => {
		if (!isOpen) return;
		const onPopState = () => {
			if (history.state?.overlay === entry.current) return;
			closing.current = false;
			setIsOpen(false);
		};
		addEventListener("popstate", onPopState);
		return () => removeEventListener("popstate", onPopState);
	}, [isOpen]);
	const onOpenChange = useCallback(
		(open: boolean) => {
			if (open) {
				entry.current = `${Date.now()}-${Math.random()}`;
				// The entry keeps the page's own state, so goBack() still knows it.
				history.pushState(
					{ ...history.state, overlay: entry.current, reopen: name },
					"",
				);
				setIsOpen(true);
			} else if (history.state?.overlay === entry.current) {
				// A second close before Back lands would go back past the page.
				if (closing.current) return;
				closing.current = true;
				history.back();
			} else setIsOpen(false);
		},
		[name],
	);
	return { isOpen, onOpenChange };
}
