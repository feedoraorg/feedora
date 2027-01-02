// SPDX-License-Identifier: AGPL-3.0-only

import type { QueryClient } from "@tanstack/react-query";
import { dropEarly } from "../../app/boot";
import { navigate, parseRoute, returnUrl } from "../../app/router";
import { ApiError } from "../../lib/api";
import { libraryFacts } from "../offline/device";

/** Whether a request was refused for want of a session: retrying won't help. */
export function isSignedOut(error: unknown): boolean {
	return (
		error instanceof ApiError &&
		error.status === 401 &&
		(error.code === "not_signed_in" || error.code === "setup_required")
	);
}

/** After a request refused for want of a session: opens sign-in, which
    returns to this page, or setup while there is no account yet. The page is
    replaced, so Back doesn't lead to it again before signing in. The articles
    kept to read offline go: whoever signed this device out may no longer have
    it. The changes not sent wait for the next sign-in, unless the account is
    gone. */
export function toSignIn(error: unknown) {
	if (!isSignedOut(error)) return;
	if (libraryFacts())
		void import("../offline/library")
			.then(({ deleteLibrary }) =>
				deleteLibrary({
					changes: (error as ApiError).code === "setup_required",
				}),
			)
			.catch(() => {
				// Tried again at the next refusal.
			});
	const here = location.pathname + location.search + location.hash;
	const route = parseRoute(here);
	if (route.view === "login" || route.view === "setup") return;
	navigate(
		(error as ApiError).code === "setup_required"
			? { view: "setup" }
			: { view: "login", next: returnUrl(here) },
		{ replace: true },
	);
}

/** Once signed in: drops what was loaded without the session, then opens
    `url` in place of sign-in or setup. */
export function signedIn(queryClient: QueryClient, url: string) {
	dropEarly();
	void queryClient.cancelQueries();
	queryClient.removeQueries();
	navigate(parseRoute(returnUrl(url)), { replace: true });
}

/** Whether the browser refuses the session cookie here. It is `Secure`, which
    browsers keep over HTTPS only, and on localhost too; Safari refuses it
    there, although it calls the page a secure context, so the browser is
    tried. With FEEDORA_ALLOW_HTTP the cookie isn't `Secure`, and the server
    says so in the page. */
export function refusesSessionCookie(): boolean {
	if (document.querySelector('meta[name="feedora-allow-http"]')) return false;
	// With cookies turned off, HTTPS wouldn't help.
	if (location.protocol === "https:" || !navigator.cookieEnabled) return false;
	const name = "feedora_try=1";
	// biome-ignore lint/suspicious/noDocumentCookie: the Cookie Store API is missing over plain HTTP
	document.cookie = `${name}; Secure; SameSite=Strict`;
	const isKept = document.cookie.includes(name);
	// biome-ignore lint/suspicious/noDocumentCookie: as above
	document.cookie = `${name}; Secure; SameSite=Strict; Max-Age=0`;
	return !isKept;
}

/** A wait before the next attempt, as "5 seconds" or "3 minutes". */
export function formatWait(seconds: number, locale: string): string {
	const [value, unit] =
		seconds < 60 ? [seconds, "second"] : [Math.ceil(seconds / 60), "minute"];
	return new Intl.NumberFormat(locale, {
		style: "unit",
		unit,
		unitDisplay: "long",
	}).format(value);
}
