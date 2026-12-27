// SPDX-License-Identifier: AGPL-3.0-only

import {
	createContext,
	type ReactNode,
	useContext,
	useEffect,
	useId,
	useRef,
} from "react";
import { Card } from "../../ui/Card";
import styles from "./Settings.module.css";
import type { Anchor } from "./sections";

/** The group the address names, if any: it scrolls into view. */
export const OpenAnchor = createContext<Anchor | null>(null);

/** A card of settings, with an optional heading and the text under it;
    `isCards` for children that are cards of their own, `isDanger` for
    actions that can't be undone. Without children, only
    the heading and text show. `anchor` is the name an address has for it. */
export function Group({
	title,
	description,
	anchor,
	isCards = false,
	isDanger = false,
	level = 3,
	children,
}: {
	title?: string;
	description?: string;
	anchor?: Anchor;
	isCards?: boolean;
	isDanger?: boolean;
	/** 2 on a page without sections, such as System: under its title. */
	level?: 2 | 3;
	children?: ReactNode;
}) {
	const id = useId();
	const Heading = level === 2 ? "h2" : "h3";
	const ref = useRef<HTMLElement>(null);
	// When it appears, which may be after its section's data has loaded, and
	// when the address comes to name it.
	const isOpen = useContext(OpenAnchor) === anchor && anchor !== undefined;
	useEffect(() => {
		if (isOpen) ref.current?.scrollIntoView();
	}, [isOpen]);
	return (
		<section
			ref={ref}
			className={isDanger ? `${styles.group} ${styles.danger}` : styles.group}
			aria-labelledby={title ? id : undefined}
			aria-describedby={description ? `${id}-help` : undefined}
		>
			{title && (
				<Heading id={id} className={styles.groupTitle}>
					{title}
				</Heading>
			)}
			{description && (
				<p id={`${id}-help`} className={styles.groupHelp}>
					{description}
				</p>
			)}
			{children &&
				(isCards ? (
					<div className={styles.cards}>{children}</div>
				) : (
					<Card className={styles.card}>{children}</Card>
				))}
		</section>
	);
}

type Labels = { "aria-labelledby": string; "aria-describedby"?: string };

/** One setting: its label and help, and the control, which they name and
    describe. */
export function Row({
	label,
	help,
	children,
}: {
	label: string;
	/** Text, perhaps with a link. */
	help?: ReactNode;
	children: (labels: Labels) => ReactNode;
}) {
	const id = useId();
	return (
		<div className={styles.row}>
			<div className={styles.text}>
				<span id={`${id}-label`} className={styles.label}>
					{label}
				</span>
				{help && (
					<p id={`${id}-help`} className={styles.help}>
						{help}
					</p>
				)}
			</div>
			<div className={styles.control}>
				{children({
					"aria-labelledby": `${id}-label`,
					"aria-describedby": help ? `${id}-help` : undefined,
				})}
			</div>
		</div>
	);
}
