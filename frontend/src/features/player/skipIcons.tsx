// SPDX-License-Identifier: AGPL-3.0-only

// The ±15 s icons: Lucide's rotate arrows (see ui/icons/icons.tsx) with
// "15" inside, as podcast apps draw them. Apart from ./icons, which the
// reader loads first, so that only the player bar's chunk holds them.
import type { ReactNode } from "react";
import iconStyles from "../../ui/icons/Icon.module.css";
import styles from "./PlayerBar.module.css";

/** Back 15 s: Lucide's rotate-ccw with "15" inside, as podcast apps
    draw it. */
export function BackIcon() {
	return (
		<Skip>
			<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
			<path d="M3 3v5h5" />
		</Skip>
	);
}

/** Forward 15 s: Lucide's rotate-cw with "15" inside. */
export function ForwardIcon() {
	return (
		<Skip>
			<path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8" />
			<path d="M21 3v5h-5" />
		</Skip>
	);
}

/** A skip's arrow with the seconds it jumps inside, a little larger than
    the other icons so that the number reads on a phone. */
function Skip({ children }: { children: ReactNode }) {
	return (
		<svg
			className={`${iconStyles.icon} ${styles.skip}`}
			viewBox="0 0 24 24"
			aria-hidden="true"
			focusable="false"
		>
			{children}
			<text
				x="12"
				y="15.25"
				textAnchor="middle"
				fontSize="9"
				fontWeight="700"
				fill="currentColor"
				stroke="none"
			>
				15
			</text>
		</svg>
	);
}
