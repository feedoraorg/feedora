import { t } from "../../lib/i18n";
import { IconButton } from "../../ui/IconButton";
import { ArrowLeftIcon, XIcon } from "../../ui/icons/icons";
import styles from "./Reader.module.css";

/** The reader bar's first control, the one that closes it (product §5,
    Layout): Close beside the list, Back where the reader shows alone. Both
    are rendered and the panes' width shows one (Reader.module.css), as the
    layout itself follows that width, with no script. */
export function CloseButton({
	backLabel = t("reader.back"),
	closeLabel = t("reader.close"),
	onClose,
}: {
	backLabel?: string;
	closeLabel?: string;
	onClose: () => void;
}) {
	return (
		<>
			<span className={styles.closeBeside}>
				<IconButton
					label={closeLabel}
					icon={<XIcon />}
					shortcut="close"
					onPress={onClose}
				/>
			</span>
			<span className={styles.closeAlone}>
				<IconButton
					label={backLabel}
					icon={<ArrowLeftIcon />}
					onPress={onClose}
				/>
			</span>
		</>
	);
}
