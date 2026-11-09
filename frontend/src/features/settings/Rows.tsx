import { type ReactNode, useId } from "react";
import styles from "./Settings.module.css";

/** A card of settings, with an optional heading and the text under it;
    `isCards` for children that are cards of their own. Without children, only
    the heading and text show. */
export function Group({
	title,
	description,
	isCards = false,
	children,
}: {
	title?: string;
	description?: string;
	isCards?: boolean;
	children?: ReactNode;
}) {
	const id = useId();
	return (
		<section
			className={styles.group}
			aria-labelledby={title ? id : undefined}
			aria-describedby={description ? `${id}-help` : undefined}
		>
			{title && (
				<h3 id={id} className={styles.groupTitle}>
					{title}
				</h3>
			)}
			{description && (
				<p id={`${id}-help`} className={styles.groupHelp}>
					{description}
				</p>
			)}
			{children && (
				<div className={isCards ? styles.cards : styles.card}>{children}</div>
			)}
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
	help?: string;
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
