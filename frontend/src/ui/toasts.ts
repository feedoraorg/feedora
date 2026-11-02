import { UNSTABLE_ToastQueue as ToastQueue } from "react-aria-components";

export type ToastContent = {
	message: string;
	/** Reverts the action the toast reports; shown as Undo, also on `z`. */
	onUndo?: () => void;
};

export const TOAST_TIMEOUT = 6000;

/** The app's toasts, shown by `<Toasts />`. */
export const toastQueue = new ToastQueue<ToastContent>({ maxVisibleToasts: 1 });

/** Shows a toast for 6 s, paused while it's hovered or focused. One shows at a
 * time: a new toast replaces the current one, whose Undo is then gone. */
export function showToast(
	message: string,
	options: { onUndo?: () => void } = {},
): void {
	toastQueue.clear();
	toastQueue.add({ message, ...options }, { timeout: TOAST_TIMEOUT });
}

/** Undoes the visible toast's action and closes it; false if there is none. */
export function undoToast(): boolean {
	const toast = toastQueue.visibleToasts[0];
	if (!toast?.content.onUndo) return false;
	toastQueue.close(toast.key);
	toast.content.onUndo();
	return true;
}
