// SPDX-License-Identifier: AGPL-3.0-only

import styles from "./Pulse.module.css";

/** A small accent dot that pulses while a model is at work, before the line
    that says so; still with reduced motion, and hidden from screen readers,
    which read the line. */
export function Pulse() {
	return <span className={styles.pulse} aria-hidden="true" data-pulse="" />;
}
