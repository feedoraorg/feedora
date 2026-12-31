// SPDX-License-Identifier: AGPL-3.0-only

import {
	Button,
	ButtonContext,
	Tag,
	TagGroup,
	type TagGroupProps,
	TagList,
	useSlottedContext,
} from "react-aria-components";
import { t } from "../lib/i18n";
import { XIcon } from "./icons/icons";
import type { Option } from "./Option";
import styles from "./Tags.module.css";

export type TagsProps<K extends string> = Pick<
	TagGroupProps,
	"aria-label" | "aria-labelledby" | "aria-describedby"
> & {
	items: readonly Option<K>[];
	/** Shown when there are no items. */
	empty: string;
	onRemove: (id: K) => void;
};

/** A list of chips, each removed by its button or by Backspace or Delete. */
export function Tags<K extends string>({
	items,
	empty,
	onRemove,
	...props
}: TagsProps<K>) {
	// Disabled by a part around it (ControlsDisabled.tsx): then nothing is
	// removed, not even by the keyboard.
	const isDisabled = !!useSlottedContext(ButtonContext)?.isDisabled;
	return (
		<TagGroup
			{...props}
			// Keys come from `items`, so they are of type K.
			onRemove={
				isDisabled
					? undefined
					: (keys) => {
							for (const key of keys) onRemove(key as K);
						}
			}
			className={styles.group}
		>
			<TagList
				items={items}
				className={styles.list}
				renderEmptyState={() => <span className={styles.empty}>{empty}</span>}
			>
				{(item) => (
					<Tag className={styles.tag} textValue={item.label}>
						<span dir="auto">{item.label}</span>
						<Button
							slot="remove"
							isDisabled={isDisabled}
							className={styles.remove}
							aria-label={t("tags.remove")}
						>
							<XIcon />
						</Button>
					</Tag>
				)}
			</TagList>
		</TagGroup>
	);
}
