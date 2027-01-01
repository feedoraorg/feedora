// SPDX-License-Identifier: AGPL-3.0-only

/** An OPML file's text: UTF-8 or UTF-16 as its byte order mark says, else
    UTF-8, else in the encoding its XML declaration names. Throws when none
    reads every byte: a character replaced by `�` would change an address. */
export function opmlText(bytes: Uint8Array): string {
	const marked =
		bytes[0] === 0xff && bytes[1] === 0xfe
			? "utf-16le"
			: bytes[0] === 0xfe && bytes[1] === 0xff
				? "utf-16be"
				: null;
	if (marked) return decode(bytes, marked);
	try {
		// First: some readers declare another encoding than the one they write.
		return decode(bytes, "utf-8");
	} catch (error) {
		const start = new TextDecoder("latin1").decode(bytes.subarray(0, 200));
		const declared = /^\s*<\?xml[^>]*\sencoding\s*=\s*["']([\w.:-]+)["']/.exec(
			start,
		)?.[1];
		if (!declared) throw error;
		return decode(bytes, declared);
	}
}

function decode(bytes: Uint8Array, encoding: string): string {
	return new TextDecoder(encoding, { fatal: true }).decode(bytes);
}
