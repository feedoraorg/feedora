// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode } from "react";
import { Button as AriaButton } from "react-aria-components";
import styles from "./Banner.module.css";

export type BannerProps = {
	children: ReactNode;
	/** One action at the end, such as Reload. */
	action?: { label: string; onPress: () => void };
};

/** A slim notice about the app, such as a lost connection. It doesn't place
    itself: its container overlays it on the content and is the live region
    that announces it. */
export function Banner({ children, action }: BannerProps) {
	return (
		<div className={styles.banner}>
			<span className={styles.text}>{children}</span>
			{action && (
				<AriaButton className={styles.action} onPress={action.onPress}>
					{action.label}
				</AriaButton>
			)}
		</div>
	);
}
