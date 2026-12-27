// SPDX-License-Identifier: AGPL-3.0-only

import { afterEach, expect, test, vi } from "vitest";
import {
	runToastAction,
	showToast,
	TOAST_TIMEOUT,
	toastQueue,
	undoToast,
} from "./toasts";

afterEach(() => {
	toastQueue.clear();
});

test("a toast shows for 6 s", () => {
	showToast("Marked 12 articles as read");
	const [toast] = toastQueue.visibleToasts;
	expect(toast?.content.message).toBe("Marked 12 articles as read");
	expect(toast?.timeout).toBe(6000);
	expect(TOAST_TIMEOUT).toBe(6000);
});

test("a new toast replaces the visible one", () => {
	const firstUndo = vi.fn();
	showToast("Marked as read", { onUndo: firstUndo });
	showToast("Link copied");
	expect(toastQueue.visibleToasts.map((t) => t.content.message)).toEqual([
		"Link copied",
	]);
	// The replaced toast's Undo is gone with it.
	expect(undoToast()).toBe(false);
	expect(firstUndo).not.toHaveBeenCalled();
	// Nothing waits behind it either.
	toastQueue.close(toastQueue.visibleToasts[0]?.key ?? "");
	expect(toastQueue.visibleToasts).toEqual([]);
});

test("undo runs the visible toast's action once and closes it", () => {
	const onUndo = vi.fn();
	showToast("Marked as read", { onUndo });
	expect(undoToast()).toBe(true);
	expect(onUndo).toHaveBeenCalledOnce();
	expect(toastQueue.visibleToasts).toEqual([]);
	expect(undoToast()).toBe(false);
	expect(onUndo).toHaveBeenCalledOnce();
});

test("undo does nothing without a toast or without an action", () => {
	expect(undoToast()).toBe(false);
	showToast("Link copied");
	expect(undoToast()).toBe(false);
	expect(toastQueue.visibleToasts).toHaveLength(1);
});

test("a follow-up action closes the toast and runs once", () => {
	const onAction = vi.fn();
	showToast("Saved", { action: { label: "Open", onAction } });
	const [toast] = toastQueue.visibleToasts;
	expect(toast?.content.action?.label).toBe("Open");
	// It is no Undo: `z` leaves it alone.
	expect(undoToast()).toBe(false);
	if (toast?.content.action) runToastAction(toast.key, toast.content.action);
	expect(onAction).toHaveBeenCalledOnce();
	expect(toastQueue.visibleToasts).toEqual([]);
});
