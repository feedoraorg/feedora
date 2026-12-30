// SPDX-License-Identifier: AGPL-3.0-only

import { afterEach, describe, expect, it, vi } from "vitest";
import { t } from "../../lib/i18n";
import * as toasts from "../../ui/toasts";
import { copyText } from "./clipboard";

function withClipboard(clipboard: Partial<Clipboard> | undefined) {
	vi.stubGlobal("navigator", { clipboard });
}

afterEach(() => {
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
});

describe("copyText", () => {
	it("copies and shows its message", async () => {
		const writeText = vi.fn().mockResolvedValue(undefined);
		withClipboard({ writeText });
		const toast = vi.spyOn(toasts, "showToast").mockImplementation(() => {});

		expect(await copyText("hello", "Copied")).toBe(true);
		expect(writeText).toHaveBeenCalledWith("hello");
		expect(toast).toHaveBeenCalledWith("Copied");
	});

	it("copies without a message when none is given", async () => {
		withClipboard({ writeText: vi.fn().mockResolvedValue(undefined) });
		const toast = vi.spyOn(toasts, "showToast").mockImplementation(() => {});

		expect(await copyText("hello")).toBe(true);
		expect(toast).not.toHaveBeenCalled();
	});

	it.each([
		["no clipboard over http", undefined, false, "reader.copyNeedsHttps"],
		["no clipboard over https", undefined, true, "reader.copyFailed"],
		[
			"a refusal",
			{ writeText: vi.fn().mockRejectedValue(new Error("no")) },
			true,
			"reader.copyFailed",
		],
	] as const)(
		"says it couldn't copy on %s",
		async (_, clipboard, isSecure, message) => {
			withClipboard(clipboard);
			vi.stubGlobal("isSecureContext", isSecure);
			const toast = vi.spyOn(toasts, "showToast").mockImplementation(() => {});

			expect(await copyText("hello", "Copied")).toBe(false);
			expect(toast).toHaveBeenCalledWith(t(message));
		},
	);
});
