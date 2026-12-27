// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode } from "react";
import { IS_DEMO } from "../lib/demo";
import { ControlsDisabled } from "./ControlsDisabled";
import styles from "./InDemo.module.css";

/** Controls that need a server, which the demo shows greyed out, after
    `note` if any, which says why. */
export function DisabledInDemo({
	note,
	children,
}: {
	note?: string;
	children: ReactNode;
}) {
	if (!IS_DEMO) return children;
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
	if (!IS_DEMO) return children;
	return <ControlsDisabled value={false}>{children}</ControlsDisabled>;
}
