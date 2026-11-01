// Icons copied from Lucide (https://lucide.dev, ISC license, notice in
// LICENSE next to this file), drawn with currentColor and hidden from
// assistive technology: the control around an icon carries the name.
import type { ReactNode } from "react";
import styles from "./Icon.module.css";

function Svg({ children }: { children: ReactNode }) {
	return (
		<svg
			className={styles.icon}
			viewBox="0 0 24 24"
			aria-hidden="true"
			focusable="false"
		>
			{children}
		</svg>
	);
}

export function EllipsisIcon() {
	return (
		<Svg>
			<circle cx="12" cy="12" r="1" />
			<circle cx="19" cy="12" r="1" />
			<circle cx="5" cy="12" r="1" />
		</Svg>
	);
}
