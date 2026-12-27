// SPDX-License-Identifier: AGPL-3.0-only

import { FileTrigger } from "react-aria-components";
import { Button, type ButtonProps } from "./Button";

/** A button that opens the file picker; `onSelect` gets the file chosen.
    Any file can be picked: phones don't know every file type, and would
    grey out the ones a filter allows. */
export function FileButton({
	onSelect,
	...props
}: Omit<ButtonProps, "onPress"> & { onSelect: (file: File) => void }) {
	return (
		<FileTrigger
			onSelect={(files) => {
				const file = files?.[0];
				if (file) onSelect(file);
			}}
		>
			<Button {...props} />
		</FileTrigger>
	);
}
