// SPDX-License-Identifier: AGPL-3.0-only

import { useEffect, useRef, useState } from "react";
import { t } from "../../lib/i18n";
import { matchKey } from "../../lib/names";
import { ComboBox } from "../../ui/ComboBox";
import { useCategories } from "./categories";

// Loaded with the field, as both are in Source details: one chunk.
export { SourceSwitch } from "../sources/SourceSwitch";

/** A source's Category in Source details: pick one, type a new name or clear
    it (product §2). `onSave` gets the name, empty for none, once it changed,
    and `onFailed` to call if it could not be saved. */
export function CategoryField({
	categoryId,
	onSave,
}: {
	categoryId: number | null;
	onSave: (name: string, onFailed: () => void) => void;
}) {
	const categories = useCategories().data ?? [];
	// Undefined while a category just made is not listed yet.
	const found =
		categoryId === null
			? ""
			: categories.find(({ id }) => id === categoryId)?.name;
	const [shown, setShown] = useState(found ?? "");
	const current = found ?? shown;
	const [value, setValue] = useState(current);
	// The name last sent, so that a pick then leaving the field saves once.
	const sent = useRef(current);
	// Shown again when it changes elsewhere, as after a rename.
	if (current !== shown) {
		setShown(current);
		setValue(current);
		sent.current = current;
	}
	// Every category until the text is changed, then those it matches.
	const typed = value === current ? "" : matchKey(value.trim());
	const options = categories
		.filter(({ name }) => !typed || matchKey(name).includes(typed))
		.map(({ name }) => ({ id: name, label: name }));
	const commit = (name: string) => {
		const trimmed = name.trim();
		if (trimmed === sent.current) return;
		const previous = sent.current;
		sent.current = trimmed;
		onSave(trimmed, () => {
			sent.current = previous;
		});
	};
	// Closing the dialog while typing keeps the name too: the field may get
	// no blur as it goes.
	const commitOnClose = useRef(() => commit(value));
	commitOnClose.current = () => commit(value);
	useEffect(() => () => commitOnClose.current(), []);
	return (
		<ComboBox
			label={t("sourceDetails.category")}
			description={t("sourceDetails.categoryHelp")}
			options={options}
			value={value}
			onChange={setValue}
			onCommit={commit}
			clearLabel={t("sourceDetails.categoryClear")}
		/>
	);
}
