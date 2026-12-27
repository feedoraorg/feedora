// SPDX-License-Identifier: AGPL-3.0-only

import { ApiError, api } from "../../lib/api";
import type { SigningIn } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";

/** The sign-in open in the browser, or null. */
export async function openSignIn(): Promise<SigningIn | null> {
	return (await api("get", "/api/browser/sign-in")).sign_in;
}

/** Opens the browser's window on `url`: answers once the page loads. */
export function startSignIn(url: string): Promise<SigningIn> {
	return api("post", "/api/browser/sign-in", { body: { url } });
}

export function endSignIn(): Promise<null> {
	return api("post", "/api/browser/sign-in/done");
}

/** The view relay's address on this page's origin. */
export function viewUrl(page: Pick<Location, "protocol" | "host">): string {
	const scheme = page.protocol === "https:" ? "wss" : "ws";
	return `${scheme}://${page.host}/api/browser/view`;
}

/** Types `text` where the browser's window has its focus: a page's field
    (any character) or the address bar. A new line is Enter. */
export function typeText(text: string): Promise<null> {
	return api("post", "/api/browser/sign-in/type", { body: { text } });
}

/** What the browser's window copied last, as text. */
export async function copiedText(): Promise<string> {
	return (await api("get", "/api/browser/sign-in/copied")).text;
}

/** What is left until `expiresAt`, as `m:ss`, never under 0:00. */
export function timeLeft(expiresAt: string, now: number): string {
	const seconds = Math.max(0, Math.ceil((Date.parse(expiresAt) - now) / 1000));
	const rest = seconds % 60;
	return `${Math.floor(seconds / 60)}:${rest < 10 ? "0" : ""}${rest}`;
}

/** The host of `url` to name the site, else `url` itself. */
export function siteOf(url: string): string {
	try {
		return new URL(url).host;
	} catch {
		return url;
	}
}

/** Why a sign-in didn't open: for an address that can't be opened, the
    guard's or Chromium's own words (a private address, a name that isn't
    resolved, the error the page showed), since trying again never helps;
    for one that isn't a site's, what to type (product §2, Signed-in sites). */
export function signInFailure(failure: unknown): string {
	if (!(failure instanceof ApiError)) return t("error.unknown");
	if (failure.code === "source_unreachable") {
		// Feedora's guard or Chromium refused, not the site: their reason.
		const reason = failure.said;
		return reason
			? t("signIn.unreachableBecause", { reason })
			: t("signIn.unreachable");
	}
	if (failure.code === "unsupported_url") return t("signIn.unsupported");
	return failure.message;
}
