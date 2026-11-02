import { useEffect } from "react";
import {
	Button as AriaButton,
	Text,
	UNSTABLE_Toast as Toast,
	UNSTABLE_ToastContent as ToastContent,
	UNSTABLE_ToastRegion as ToastRegion,
} from "react-aria-components";
import { t } from "../lib/i18n";
import { isShortcutPress } from "../lib/keys";
import styles from "./Toast.module.css";
import { toastQueue, undoToast } from "./toasts";

/** The toast region, bottom center over the content. Mounted once; toasts
    come from `showToast()`. */
export function Toasts() {
	useEffect(() => {
		const onKeyDown = (event: KeyboardEvent) => {
			if (event.key === "z" && isShortcutPress(event) && undoToast()) {
				event.preventDefault();
			}
		};
		document.addEventListener("keydown", onKeyDown);
		return () => document.removeEventListener("keydown", onKeyDown);
	}, []);

	return (
		<ToastRegion
			queue={toastQueue}
			className={styles.region}
			aria-label={t("toast.region")}
		>
			{({ toast }) => (
				<Toast toast={toast} className={styles.toast}>
					<ToastContent className={styles.content}>
						<Text slot="title">{toast.content.message}</Text>
					</ToastContent>
					{toast.content.onUndo && (
						<AriaButton className={styles.action} onPress={undoToast}>
							{t("toast.undo")}
						</AriaButton>
					)}
				</Toast>
			)}
		</ToastRegion>
	);
}
