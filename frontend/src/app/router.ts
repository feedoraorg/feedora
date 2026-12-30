// SPDX-License-Identifier: AGPL-3.0-only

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
	/** The Stream's articles published today. */
	| { view: "today" }
	| { view: "source"; id: number }
	| { view: "saved"; id: number }
	| { view: "topic"; id: number }
	/** The articles of a category's sources. */
	| { view: "category"; id: number }
	| { view: "starred" }
	/** The articles picked for the next digest. */
	| { view: "picked" }
	| { view: "search"; q: string }
	/** Every highlight, newest first; `q`: the words searched for. */
	| { view: "highlights"; q: string }
	/** More like this: the articles nearest article `id`. */
	| { view: "similar"; id: number }
	/** A trend's articles, at `/trending/:id`. */
	| { view: "trend"; id: number }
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
	/** Picking articles for the next digest. */
	| { view: "pick" }
	/** The current trends. */
	| { view: "trending" }
	/** The Sources page, with source `id`'s details open. */
	| { view: "sources"; id: number | null }
	| { view: "system" | "setup" | "notFound" };

const pages = ["system", "setup"] as const;

export function parseRoute(url: string): Route {
	const { pathname, searchParams, hash } = new URL(url, "http://localhost");
	const [, base = "", item] =
		pathname.match(/^(.*?)(?:\/item\/(\d+))?\/?$/) ?? [];
	const [, view = "", id] = base.match(/^\/([a-z]+)(?:\/(\d+))?$/) ?? [];
	// Ids start at 1.
	if ([id, item].some((n) => n && !(Number.isSafeInteger(Number(n)) && +n)))
		return { view: "notFound" };
	const itemId = item ? Number(item) : null;
	if (base === "") return { view: "stream", itemId };
	if (
		(view === "source" ||
			view === "saved" ||
			view === "topic" ||
			view === "category" ||
			view === "similar") &&
		id
	)
		return { view, id: Number(id), itemId };
	if ((view === "digests" || view === "sources") && !item)
		return { view, id: id ? Number(id) : null };
	if (view === "trending" && id)
		return { view: "trend", id: Number(id), itemId };
	if (view === "trending" && !item) return { view };
	if (id) return { view: "notFound" };
	if (view === "today" || view === "starred" || view === "picked")
		return { view, itemId };
	if (view === "search" || view === "highlights")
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
	if (pathname === "/digests/pick") return { view: "pick" };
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
	if (route.view === "pick") return "/digests/pick";
	if (route.view === "digests" || route.view === "sources") {
		return route.id === null ? `/${route.view}` : `/${route.view}/${route.id}`;
	}
	if (!("itemId" in route))
		return route.view === "notFound" ? "/" : `/${route.view}`;
	const base =
		route.view === "stream"
			? ""
			: route.view === "trend"
				? `/trending/${route.id}`
				: "id" in route
					? `/${route.view}/${route.id}`
					: `/${route.view}`;
	const item = route.itemId === null ? "" : `/item/${route.itemId}`;
	const path = `${base}${item}` || "/";
	if (route.view === "highlights")
		return route.q ? `${path}?${new URLSearchParams({ q: route.q })}` : path;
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

/** A view on Back's way: its key (viewKey) and its entry's `n`; `added`
    for a source opened by Add source. */
export type ViewMark = { url: string; n: number; added?: boolean };

/** Where a history entry sits (architecture §14, Router): `n`, its place
    among the app's entries, and `views`, the views under it and its own. */
export type Place = { n: number; views: ViewMark[] };

/** The view an app URL shows, without its open article or Settings
    section: Back's way holds each view once. */
export function viewKey(url: string): string {
	const { pathname, search } = new URL(url, "http://localhost");
	const path = pathname.replace(/\/item\/\d+\/?$/, "") || "/";
	return path + (path === "/search" ? search : "");
}

/** The place of an entry's `state`, or of one the app didn't write (opened
    from outside): a view of its own, `key`, at 0. */
export function placeOf(state: unknown, key: string): Place {
	const s = (state ?? {}) as Partial<Record<keyof Place, unknown>>;
	if (typeof s.n === "number" && Array.isArray(s.views) && s.views.length > 0)
		return { n: s.n, views: s.views as ViewMark[] };
	return { n: 0, views: [{ url: key, n: 0 }] };
}

/** `place` with only the views whose entries the browser still has, `reach`
    entries back at most: browsers keep 50 entries and drop the oldest, and
    going back to a dropped one would never land. */
export function kept(place: Place, reach: number): Place {
	return {
		n: place.n,
		views: place.views.filter((view) => place.n - view.n <= reach),
	};
}

/** How openView() opens view `key` from `place`: the entries to go back
    over, the views to open again from there (`again`), then the view pushed
    over them ("push"), in place of the view shown ("replace"), or nothing
    more, when going back lands on it. A view already on Back's way moves to
    its top: Back retraces the views opened, each once, at its newest visit. */
export function viewMove(
	place: Place,
	key: string,
	{ replace = false, added = false } = {},
): { back: number; again: ViewMark[]; open: "replace" | "push" | null } {
	const { views } = place;
	const at = views.findIndex((view) => view.url === key);
	const earlier = views[at];
	const under = views[at - 1];
	if (earlier && (under === undefined || at === views.length - 1))
		return { back: place.n - earlier.n, again: [], open: null };
	if (earlier && under)
		return {
			back: place.n - under.n,
			again: views.slice(at + 1),
			open: "push",
		};
	const shown = views.at(-1) ?? { url: key, n: place.n };
	if (replace || (added && shown.added))
		return { back: place.n - shown.n, again: [], open: "replace" };
	return { back: 0, again: [], open: "push" };
}

function here(): Place {
	return placeOf(history.state, viewKey(location.href));
}

// While the app goes back over entries (goBackBy), what would read or change
// the history waits for it to land, and the page shown stays `shownUrl`: the
// entries gone over, and the one landed on before a view is pushed over it,
// never show.
let isMoving = false;
let shownUrl: string | null = null;
let waiting: (() => void)[] = [];

/** Goes back `count` entries, then runs `then`; with none, runs it now.
    With `settle`, `then` waits for the overlays gone over to finish closing
    (whenClosed). */
function goBackBy(count: number, then: () => void, { settle = false } = {}) {
	// Never further than the browser can go: no popstate would come.
	if (count <= 0 || count > entriesBehind()) return then();
	isMoving = true;
	shownUrl ??= location.href;
	const land = () => {
		isMoving = false;
		then();
		// The page `then` opened shows now, or the one landed on; unless `then`
		// goes back further, still from the page shown.
		if (!isMoving) {
			shownUrl = null;
			notify();
		}
		const queued = waiting;
		waiting = [];
		for (const run of queued) run();
	};
	addEventListener("popstate", () => (settle ? whenClosed(land) : land()), {
		once: true,
	});
	history.go(-count);
}

/** How many entries the browser keeps behind entry `index` of the Navigation
    API's `entries` ones, with a history `length` long. Firefox goes on
    counting there the entries it dropped (50 kept): they are the ones over
    the length. */
export function reachOf(
	index: number,
	entries: number,
	length: number,
): number {
	return Math.max(index - Math.max(entries - length, 0), 0);
}

/** How many entries the browser keeps behind the current one; without the
    Navigation API, the app's page is taken to be the newest entry, as it is
    unless Back was pressed. */
function entriesBehind(): number {
	const index =
		typeof navigation === "undefined" ? null : navigation.currentEntry?.index;
	return index == null
		? history.length - 1
		: reachOf(index, navigation.entries().length, history.length);
}

// Long enough for the drawer's 180 ms exit, short enough for an overlay
// that stays open.
const MAX_CLOSING = 500;

/** Runs `run` once no overlay is closing and a frame without it has painted,
    at most MAX_CLOSING later. The browser keeps a picture of the page an
    entry leaves, which Android Chrome shows during its Back gesture: a view
    opened from the drawer this way never leaves the drawer in it. */
function whenClosed(run: () => void) {
	const start = performance.now();
	let frames = 0;
	const check = () => {
		frames += 1;
		const isClosing =
			frames < 3 || document.querySelector("[data-exiting]") !== null;
		if (isClosing && performance.now() - start < MAX_CLOSING)
			requestAnimationFrame(check);
		else requestAnimationFrame(run);
	};
	requestAnimationFrame(check);
}

/** Runs `run` once the app has landed, if it is going back. */
function whenLanded(run: () => void): boolean {
	if (!isMoving) return false;
	waiting.push(run);
	return true;
}

function notify() {
	for (const listener of listeners) listener();
}

/** Opens `route`; going to the current URL replaces it, so Back never repeats
    it. Leaving from an open overlay takes the entry it added (see
    useBackClosable), so Back returns to the page under it, not to an
    overlay that is gone, unless the overlay reopens there. Views from the
    sidebar open with openView() instead. */
export function navigate(route: Route, { replace = false } = {}) {
	if (whenLanded(() => navigate(route, { replace }))) return;
	if (pastOverlays(() => navigate(route, { replace }))) return;
	const url = routeUrl(route);
	const current = location.pathname + location.search + location.hash;
	const place = here();
	if (url === current) history.replaceState(history.state, "", url);
	else if (replace) {
		// Another page in its place: an overlay entry is no longer its own.
		const { overlay: _, reopen: __, ...state } = history.state ?? {};
		history.replaceState({ ...state, ...retitled(place, url) }, "", url);
	} else if (history.state?.overlay && !history.state.reopen) {
		// The overlay's entry is already one over its page, and no longer the
		// overlay's.
		const token = history.state.overlay;
		overlays = overlays.filter((overlay) => overlay.token !== token);
		history.replaceState({ ...IN_APP, ...place }, "", url);
	} else
		history.pushState(
			{ ...IN_APP, n: place.n + 1, views: place.views },
			"",
			url,
		);
	notify();
}

/** `place` with `url` in its entry: a view's own entry that shows another
    view (a search's new words, a saved page in place of /save) becomes it. */
function retitled(place: Place, url: string): Place {
	const views = [...place.views];
	const shown = views.at(-1);
	if (shown?.n === place.n)
		views[views.length - 1] = { url: viewKey(url), n: shown.n };
	return { n: place.n, views };
}

/** Opens a view as the sidebar does (product.md, Back): over the page shown,
    so Back retraces the views opened, each once (viewMove). `replace` puts it in the shown view's place (the view after a
    delete); `added`, for a source Add source opened, does so over another
    one just added. */
export function openView(
	route: Route,
	options: { replace?: boolean; added?: boolean } = {},
) {
	if (whenLanded(() => openView(route, options))) return;
	// Past the drawer first, once it has closed (whenClosed).
	if (pastOverlays(() => openView(route, options), { settle: true })) return;
	const url = routeUrl(route);
	const key = viewKey(url);
	const { back, again, open } = viewMove(
		kept(here(), entriesBehind()),
		key,
		options,
	);
	goBackBy(
		back,
		() => {
			let place = kept(here(), entriesBehind());
			const push = (mark: ViewMark, to: string) => {
				const n = place.n + 1;
				const views = [...place.views, { ...mark, n }];
				history.pushState({ ...IN_APP, n, views }, "", to);
				place = { n, views };
			};
			if (open === "push") {
				for (const mark of again) push(mark, mark.url);
				push({ url: key, n: 0, added: options.added }, url);
			} else {
				const {
					overlay: _,
					reopen: __,
					top: ___,
					...state
				} = history.state ?? {};
				const views = [...place.views];
				if (open === "replace")
					views[views.length - 1] = {
						url: key,
						n: place.n,
						added: options.added,
					};
				// Landing on the view, its article closes.
				if (open === "replace" || url !== location.pathname + location.search)
					history.replaceState({ ...state, n: place.n, views }, "", url);
			}
			notify();
		},
		{ settle: true },
	);
}

/** Goes back to the app's previous page, or opens `fallback` in place of the
    current one when the app was opened on it, as from a link. */
export function goBack(fallback: Route) {
	if (whenLanded(() => goBack(fallback))) return;
	if (pastOverlays(() => goBack(fallback))) return;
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

/** How a link opens its URL: `as: "view"` for the sidebar's (openView),
    `replace` for another item in place of the open one. */
export type LinkOptions = { as?: "view"; replace?: boolean };

/** Opens an app URL, as links do through React Aria's RouterProvider. */
export function openUrl(href: string, options?: LinkOptions) {
	if (options?.as === "view") openView(parseRoute(href));
	else navigate(parseRoute(href), { replace: options?.replace === true });
}

/** The URL the page shows: the current one, except while the app goes back
    over entries on its way to another page. */
function shownHref(): string {
	return shownUrl ?? location.href;
}

/** The current route; re-renders on navigate() and on Back and Forward. */
export function useRoute(): Route {
	const url = useSyncExternalStore(subscribe, shownHref);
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
				const place = here();
				history.pushState(
					{
						...history.state,
						...place,
						n: place.n + 1,
						overlay: entry.current,
						reopen: name,
					},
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

// The overlays open over the page with an entry of their own
// (useBackWhileOpen), and the `n` of that entry.
type Overlay = { token: string; n: number };
let overlays: Overlay[] = [];

let isWatching = false;

/** From the first overlay on, before the overlays' own listeners: Back, or
    going back over them, drops the overlays whose entry was left. */
function watchOverlays() {
	if (isWatching) return;
	isWatching = true;
	addEventListener("popstate", () => {
		const { n } = here();
		overlays = overlays.filter(
			(overlay) =>
				overlay.n < n ||
				(overlay.n === n && history.state?.overlay === overlay.token),
		);
	});
}

/** From over open overlays (useBackWhileOpen), goes back past their entries
    first, then runs `then`, so a page opened from a dialog, or Back from it,
    leaves no step that was the dialog's. */
function pastOverlays(then: () => void, { settle = false } = {}): boolean {
	if (!overlays.some((open) => open.token === history.state?.overlay))
		return false;
	const lowest = Math.min(...overlays.map((open) => open.n));
	overlays = [];
	goBackBy(here().n - lowest + 1, then, { settle });
	return true;
}

/** Leaves `overlay`'s entry, and any above it, unless it was left already. */
function leave(overlay: Overlay) {
	if (!overlays.includes(overlay)) return;
	if (whenLanded(() => leave(overlay))) return;
	overlays = overlays.filter((open) => open.n < overlay.n);
	goBackBy(here().n - overlay.n + 1, () => {});
}

/** Makes an overlay that something else opens and closes close on Back, as
    phone apps do (product.md, Back): while `isOpen`, it has a history entry
    on the same URL, and Back calls `close`. Closed any other way, the app
    goes back over that entry, so Back and Forward never open it again. The
    entry is added once, StrictMode's second effect finding it there. */
export function useBackWhileOpen(isOpen: boolean, close: () => void) {
	const mine = useRef<Overlay | null>(null);
	const onClose = useRef(close);
	useEffect(() => {
		onClose.current = close;
	});
	useEffect(() => {
		if (!isOpen) {
			if (mine.current) leave(mine.current);
			mine.current = null;
			return;
		}
		watchOverlays();
		if (!mine.current || !overlays.includes(mine.current)) {
			const place = here();
			const overlay = {
				token: `${Date.now()}-${Math.random()}`,
				n: place.n + 1,
			};
			history.pushState(
				{
					...history.state,
					...place,
					n: overlay.n,
					overlay: overlay.token,
				},
				"",
			);
			overlays.push(overlay);
			mine.current = overlay;
		}
		const onPopState = () => {
			if (mine.current && !overlays.includes(mine.current)) {
				mine.current = null;
				onClose.current();
			}
		};
		addEventListener("popstate", onPopState);
		return () => removeEventListener("popstate", onPopState);
	}, [isOpen]);
	// Unmounted while open, as a dialog its page stops showing: its entry
	// goes too, after StrictMode's remount had its chance to keep it.
	const isMounted = useRef(false);
	useEffect(() => {
		isMounted.current = true;
		return () => {
			isMounted.current = false;
			queueMicrotask(() => {
				if (isMounted.current || !mine.current) return;
				leave(mine.current);
				mine.current = null;
			});
		};
	}, []);
}
