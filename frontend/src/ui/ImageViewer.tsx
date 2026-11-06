import { useDeferredValue } from "react";
import {
	Dialog as AriaDialog,
	Modal,
	ModalOverlay,
} from "react-aria-components";
import { t } from "../lib/i18n";
import { IconButton } from "./IconButton";
import styles from "./ImageViewer.module.css";
import { XIcon } from "./icons/icons";

export type ImageViewerProps = {
	/** The image shown, kept while the viewer closes. */
	image: { src: string; alt: string } | null;
	isOpen: boolean;
	onOpenChange: (isOpen: boolean) => void;
};

/** An image at full size over the page, scaled down only to fit the screen.
    Escape, Close or a click beside the image closes it; focus returns to the
    image that opened it. */
export function ImageViewer({ image, isOpen, onOpenChange }: ImageViewerProps) {
	return (
		<ModalOverlay
			// Opens and closes as a transition (./openState).
			isOpen={useDeferredValue(isOpen)}
			onOpenChange={onOpenChange}
			isDismissable
			className={styles.overlay}
		>
			<Modal className={styles.modal}>
				<AriaDialog
					aria-label={image?.alt.trim() || t("imageViewer.label")}
					className={styles.dialog}
				>
					{({ close }) => (
						<>
							{image && (
								<img
									src={image.src}
									alt={image.alt}
									decoding="async"
									referrerPolicy="no-referrer"
									className={styles.image}
								/>
							)}
							<div className={styles.close}>
								<IconButton
									label={t("dialog.close")}
									icon={<XIcon />}
									onPress={close}
								/>
							</div>
						</>
					)}
				</AriaDialog>
			</Modal>
		</ModalOverlay>
	);
}
