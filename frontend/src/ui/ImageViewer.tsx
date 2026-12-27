// SPDX-License-Identifier: AGPL-3.0-only

import { useDeferredValue, useEffect, useRef, useState } from "react";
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
    image that opened it. Pinching, a double-tap or Ctrl + wheel zooms the
    image alone, and a drag pans it once zoomed. */
export function ImageViewer({ image, isOpen, onOpenChange }: ImageViewerProps) {
	const [overlay, setOverlay] = useState<HTMLDivElement | null>(null);
	const gestured = useZoom(overlay);
	return (
		<ModalOverlay
			ref={setOverlay}
			// Opens and closes as a transition (./openState).
			isOpen={useDeferredValue(isOpen)}
			onOpenChange={onOpenChange}
			isDismissable
			// A drag or a pinch that ends beside the image isn't a click there.
			shouldCloseOnInteractOutside={() => !gestured.current}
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
									// A drag pans it (./zoomGestures), never a drag and drop.
									draggable={false}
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

/** Zooms and pans the image inside `overlay` (./zoomGestures, loaded when the
    viewer first opens). Returns whether the current or last press moved or
    zoomed. */
function useZoom(overlay: HTMLElement | null) {
	const gestured = useRef(false);
	useEffect(() => {
		if (!overlay) return;
		let current = true;
		let detach: (() => void) | undefined;
		import("./zoomGestures").then(({ attachZoom }) => {
			if (current) detach = attachZoom(overlay, gestured);
		});
		return () => {
			current = false;
			detach?.();
		};
	}, [overlay]);
	return gestured;
}
