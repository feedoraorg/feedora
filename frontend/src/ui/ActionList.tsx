// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode } from "react";
import { GridList, GridListItem, type Key } from "react-aria-components";
import styles from "./ActionList.module.css";

export type ActionListProps<T extends { id: Key }> = {
	/** The accessible name of the list. */
	label: string;
	items: readonly T[];
	/** A row's name: all it is read as (a grid row reads none of its
	    content), and typed to reach it. */
	textOf: (item: T) => string;
	/** What a row shows; it may hold buttons of its own. */
	children: (item: T) => ReactNode;
	/** Pressing a row, or Enter on it. */
	onAction: (key: Key) => void;
	/** Rows that a press does nothing to, though their own buttons work. */
	isInert?: (item: T) => boolean;
};

/** A list whose rows are pressed to act on them: the arrow keys move
    between rows, Enter presses, Tab reaches a row's own buttons. */
export function ActionList<T extends { id: Key }>({
	label,
	items,
	textOf,
	children,
	onAction,
	isInert,
}: ActionListProps<T>) {
	return (
		<GridList
			aria-label={label}
			items={items}
			onAction={onAction}
			keyboardNavigationBehavior="tab"
			className={styles.list}
		>
			{(item) => (
				<GridListItem
					id={item.id}
					textValue={textOf(item)}
					className={styles.row}
					data-inert={isInert?.(item) || undefined}
				>
					{children(item)}
				</GridListItem>
			)}
		</GridList>
	);
}
