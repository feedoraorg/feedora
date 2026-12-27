// SPDX-License-Identifier: AGPL-3.0-only

import {
	Button as AriaButton,
	Text,
	UNSTABLE_Toast as Toast,
	UNSTABLE_ToastContent as ToastContent,
	UNSTABLE_ToastRegion as ToastRegion,
} from "react-aria-components";
import { t } from "../lib/i18n";
import { useShortcut } from "../lib/shortcuts";
import styles from "./Toast.module.css";
import { runToastAction, toastQueue, undoToast } from "./toasts";

/** The toast region, bottom center over the content. Mounted once; toasts
    come from `showToast()`. */
export function Toasts() {
	useShortcut("undo", undoToast);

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
					{toast.content.action && (
						<AriaButton
							className={styles.action}
							onPress={() =>
								toast.content.action &&
								runToastAction(toast.key, toast.content.action)
							}
						>
							{toast.content.action.label}
						</AriaButton>
					)}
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
