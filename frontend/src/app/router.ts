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
	/** The articles picked for the next digest. */
	| { view: "picked" }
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
	/** Picking articles for the next digest. */
	| { view: "pick" }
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
	if (view === "starred" || view === "picked") return { view, itemId };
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

/** Where a history entry sits (architecture §14, Router): `depth` entries
    the app pushed over its view, the stack resting on Stream's own entry
    (`home`) or on a view opened over Stream (`overHome`). */
export type Stack = { depth: number; home: boolean; overHome: boolean };

/** The stack of an entry's `state`, or of one the app didn't write (opened
    from outside): a view of its own, which is Stream's when `atStream`. */
export function stackOf(state: unknown, atStream: boolean): Stack {
	const s = (state ?? {}) as Partial<Record<keyof Stack, unknown>>;
	if (typeof s.depth !== "number")
		return { depth: 0, home: atStream, overHome: false };
	return {
		depth: s.depth,
		home: s.home === true,
		overHome: s.overHome === true,
	};
}

/** How the sidebar opens a view from `stack`: the entries to go back over,
    then the view in place of the one landed on ("replace"), over Stream
    ("push"), or nothing more, when going back lands on Stream. */
export function viewMove(
	stack: Stack,
	toStream: boolean,
): { back: number; open: "replace" | "push" | null } {
	if (toStream && !stack.home && stack.overHome)
		return { back: stack.depth + 1, open: null };
	if (!toStream && stack.home) return { back: stack.depth, open: "push" };
	return { back: stack.depth, open: "replace" };
}

function atStream() {
	return location.pathname === "/" && location.search === "";
}

// While the app goes back over entries (goBackBy), what would read or change
// the history waits for it to land.
let isMoving = false;
let waiting: (() => void)[] = [];

/** Goes back `count` entries, then runs `then`; with none, runs it now. */
function goBackBy(count: number, then: () => void) {
	if (count <= 0) return then();
	isMoving = true;
	addEventListener(
		"popstate",
		() => {
			isMoving = false;
			then();
			const queued = waiting;
			waiting = [];
			for (const run of queued) run();
		},
		{ once: true },
	);
	history.go(-count);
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
	const stack = stackOf(history.state, atStream());
	if (url === current) history.replaceState(history.state, "", url);
	else if (replace) {
		// Another page in its place: an overlay entry is no longer its own.
		const { overlay: _, reopen: __, ...state } = history.state ?? {};
		history.replaceState({ ...state, ...stack }, "", url);
	} else if (history.state?.overlay && !history.state.reopen) {
		// The overlay's entry is already one over its page, and no longer the
		// overlay's.
		const token = history.state.overlay;
		overlays = overlays.filter((overlay) => overlay.token !== token);
		history.replaceState({ ...IN_APP, ...stack }, "", url);
	} else
		history.pushState({ ...IN_APP, ...stack, depth: stack.depth + 1 }, "", url);
	notify();
}

/** Opens a view as the sidebar does (product.md, Back): in place of the view
    shown and whatever was opened over it, so Back from any view returns to
    Stream, and from Stream leaves the app. */
export function openView(route: Route) {
	if (whenLanded(() => openView(route))) return;
	const toStream = route.view === "stream" && route.itemId === null;
	const { back, open } = viewMove(stackOf(history.state, atStream()), toStream);
	goBackBy(back, () => {
		if (open === null) return;
		const url = routeUrl(route);
		const { overlay: _, reopen: __, top: ___, ...state } = history.state ?? {};
		const root = stackOf(state, atStream());
		if (open === "push")
			history.pushState(
				{ ...IN_APP, depth: 0, home: false, overHome: true },
				"",
				url,
			);
		else
			history.replaceState(
				toStream
					? { ...state, depth: 0, home: true, overHome: false }
					: { ...state, depth: 0, home: false, overHome: root.overHome },
				"",
				url,
			);
		notify();
	});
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
				const stack = stackOf(history.state, atStream());
				history.pushState(
					{
						...history.state,
						...stack,
						depth: stack.depth + 1,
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
// (useBackWhileOpen), and the depth of that entry.
type Overlay = { token: string; depth: number };
let overlays: Overlay[] = [];

let isWatching = false;

/** From the first overlay on, before the overlays' own listeners: Back, or
    going back over them, drops the overlays whose entry was left. */
function watchOverlays() {
	if (isWatching) return;
	isWatching = true;
	addEventListener("popstate", () => {
		const { depth } = stackOf(history.state, atStream());
		overlays = overlays.filter(
			(overlay) =>
				overlay.depth < depth ||
				(overlay.depth === depth && history.state?.overlay === overlay.token),
		);
	});
}

/** From over open overlays (useBackWhileOpen), goes back past their entries
    first, then runs `then`, so a page opened from a dialog, or Back from it,
    leaves no step that was the dialog's. */
function pastOverlays(then: () => void): boolean {
	if (!overlays.some((open) => open.token === history.state?.overlay))
		return false;
	const lowest = Math.min(...overlays.map((open) => open.depth));
	const { depth } = stackOf(history.state, atStream());
	overlays = [];
	goBackBy(depth - lowest + 1, then);
	return true;
}

/** Leaves `overlay`'s entry, and any above it, unless it was left already. */
function leave(overlay: Overlay) {
	if (!overlays.includes(overlay)) return;
	if (whenLanded(() => leave(overlay))) return;
	overlays = overlays.filter((open) => open.depth < overlay.depth);
	const { depth } = stackOf(history.state, atStream());
	goBackBy(depth - overlay.depth + 1, () => {});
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
			const stack = stackOf(history.state, atStream());
			const overlay = {
				token: `${Date.now()}-${Math.random()}`,
				depth: stack.depth + 1,
			};
			history.pushState(
				{
					...history.state,
					...stack,
					depth: overlay.depth,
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
