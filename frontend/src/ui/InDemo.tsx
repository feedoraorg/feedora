// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode } from "react";
import { ControlsDisabled } from "./ControlsDisabled";
import styles from "./InDemo.module.css";

// Both compare the mode themselves, not through lib/demo's IS_DEMO: only then
// does Vite drop ControlsDisabled from Feedora's own build, where it would add
// the controls it names, 20 kB gzipped, to the initial JavaScript.

/** Controls that need a server, which the demo shows greyed out, after
    `note` if any, which says why. */
export function DisabledInDemo({
	note,
	children,
}: {
	note?: string;
	children: ReactNode;
}) {
	if (import.meta.env.MODE !== "demo") return children;
	return (
		<>
			{note && <p className={styles.note}>{note}</p>}
			<ControlsDisabled value={true}>{children}</ControlsDisabled>
		</>
	);
}

/** Settings that work in the demo too: those this browser keeps, and those
    the demo keeps in this tab (demo/server.ts). */
export function WorksInDemo({ children }: { children: ReactNode }) {
	if (import.meta.env.MODE !== "demo") return children;
	return <ControlsDisabled value={false}>{children}</ControlsDisabled>;
}
