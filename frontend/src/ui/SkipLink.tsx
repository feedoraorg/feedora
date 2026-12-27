// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode } from "react";
import { Button } from "react-aria-components";
import styles from "./SkipLink.module.css";

export type SkipLinkProps = {
	children: ReactNode;
	/** Moves the focus to what the link names. */
	onPress: () => void;
};

/** A button among the first of the page, shown only while it has the focus:
    it takes the keyboard past what every page repeats, such as a long
    navigation. */
export function SkipLink({ children, onPress }: SkipLinkProps) {
	return (
		<Button className={styles.link} onPress={onPress}>
			{children}
		</Button>
	);
}
