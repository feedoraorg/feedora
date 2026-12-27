// SPDX-License-Identifier: AGPL-3.0-only

import { t } from "../../lib/i18n";
import { IconButton } from "../../ui/IconButton";
import { ArrowLeftIcon } from "../../ui/icons/icons";

/** The reader bar's first control (product §5, Layout): Back, at every
    width and in Focus, as the browser's Back, which Esc also does. Going
    back to the list hides the reader. */
export function BackButton({
	label = t("reader.back"),
	onBack,
}: {
	label?: string;
	onBack: () => void;
}) {
	return (
		<IconButton
			label={label}
			icon={<ArrowLeftIcon />}
			shortcut="close"
			onPress={onBack}
		/>
	);
}
