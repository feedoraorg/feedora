// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode } from "react";
import styles from "./Card.module.css";

/** A card (product §5, App cards): what the app adds rather than the
    article, and a group of Settings. `ai` marks what a model wrote, with an
    accent rule on its leading edge. */
export function Card({
	ai = false,
	as: Tag = "div",
	className,
	children,
	...props
}: {
	ai?: boolean;
	as?: "div" | "section" | "article";
	className?: string;
	children: ReactNode;
	"aria-label"?: string;
	"aria-labelledby"?: string;
	"aria-describedby"?: string;
	id?: string;
	role?: string;
}) {
	return (
		<Tag
			{...props}
			className={`${styles.card} ${ai ? styles.ai : ""} ${className ?? ""}`}
		>
			{children}
		</Tag>
	);
}

/** A card's first row: its icon, its name, muted details cut with an
    ellipsis, then its actions at the row's end. A `title` that is no text,
    such as tabs, fills the row. */
export function CardHeader({
	icon,
	title,
	details,
	isDetailsWhole = false,
	actions,
	className,
}: {
	icon?: ReactNode;
	title: ReactNode;
	details?: ReactNode;
	/** The details are never cut, such as a count: the name wraps instead. */
	isDetailsWhole?: boolean;
	actions?: ReactNode;
	className?: string;
}) {
	return (
		<div
			className={`${styles.header} ${isDetailsWhole ? styles.whole : ""} ${className ?? ""}`}
		>
			{icon && <span className={styles.icon}>{icon}</span>}
			{title}
			{details && <span className={styles.details}>{details}</span>}
			{actions && <span className={styles.actions}>{actions}</span>}
		</div>
	);
}

/** A card's name, in its header. */
export function CardTitle({
	as: Tag = "span",
	id,
	tabIndex,
	children,
}: {
	as?: "span" | "h2" | "h3";
	id?: string;
	/** -1 for a title the focus is moved to, when the control it had goes. */
	tabIndex?: -1;
	children: ReactNode;
}) {
	return (
		<Tag id={id} tabIndex={tabIndex} className={styles.title}>
			{children}
		</Tag>
	);
}

/** One row of a card, under a hairline. */
export function CardRow({
	className,
	children,
}: {
	className?: string;
	children: ReactNode;
}) {
	return <div className={`${styles.row} ${className ?? ""}`}>{children}</div>;
}

/** A notice (product §5, App cards): a card of one row, its icon, its text,
    which wraps, and its action at the end. */
export function Notice({
	icon,
	ai = false,
	action,
	role,
	children,
}: {
	icon: ReactNode;
	ai?: boolean;
	action?: ReactNode;
	role?: "status" | "alert";
	children: ReactNode;
}) {
	return (
		<Card ai={ai}>
			<div className={styles.notice}>
				<span className={styles.icon}>{icon}</span>
				<p role={role} className={styles.noticeText}>
					{children}
				</p>
				{action && <span className={styles.actions}>{action}</span>}
			</div>
		</Card>
	);
}
