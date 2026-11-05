import type { QueryClient } from "@tanstack/react-query";
import { dropEarly } from "../../app/boot";
import { navigate, parseRoute, returnUrl } from "../../app/router";
import { ApiError } from "../../lib/api";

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
    replaced, so Back doesn't lead to it again before signing in. */
export function toSignIn(error: unknown) {
	if (!isSignedOut(error)) return;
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
