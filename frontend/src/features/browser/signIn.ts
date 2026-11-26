import { api } from "../../lib/api";
import type { SigningIn } from "../../lib/apiTypes";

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

/** The X keysym that types `char`: Latin-1 is its own code, any other
    character its code point plus 0x1000000; a new line is Return and a tab
    Tab. Null for another control character, which types nothing. */
export function keysymOf(char: string): number | null {
	if (char === "\n") return 0xff0d;
	if (char === "\t") return 0xff09;
	const code = char.codePointAt(0) ?? 0;
	if (code < 0x20 || (code >= 0x7f && code < 0xa0)) return null;
	if ((code >= 0x20 && code <= 0x7e) || (code >= 0xa0 && code <= 0xff))
		return code;
	return 0x1000000 + code;
}

/** The keysyms that type `text`, one per character. */
export function keysymsOf(text: string): number[] {
	return [...text.replace(/\r\n?/g, "\n")]
		.map(keysymOf)
		.filter((keysym) => keysym !== null);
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
