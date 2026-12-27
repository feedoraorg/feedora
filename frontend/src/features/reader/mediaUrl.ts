// SPDX-License-Identifier: AGPL-3.0-only

/** A media file's address over https, as images are (architecture §14): the
    CSP allows only https media. Null for an address that is no http(s) web
    address. The renderer (./markdown) and the article's media file
    (./MediaFile) both play through it; it imports nothing, so the renderer
    still loads on its own. */
export function httpsUrl(url: string): string | null {
	let parsed: URL;
	try {
		parsed = new URL(url);
	} catch {
		return null;
	}
	if (parsed.protocol !== "https:" && parsed.protocol !== "http:") return null;
	parsed.protocol = "https:";
	return parsed.href;
}
