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
import { MinusIcon, PlusIcon, XIcon } from "./icons/icons";
import type { attachZoom } from "./zoomGestures";

// Two presses from fitted to the largest (./zoom, MAX_SCALE).
const ZOOM_STEP = 2;

export type ImageViewerProps = {
	/** The image shown, kept while the viewer closes. */
	image: { src: string; alt: string } | null;
	isOpen: boolean;
	onOpenChange: (isOpen: boolean) => void;
};

/** An image at full size over the page, scaled down only to fit the screen.
    Escape, Close or a click beside the image closes it; focus returns to the
    image that opened it. Zoom in and Zoom out, pinching, a double-tap or
    Ctrl + wheel zoom the image alone. Once zoomed, a drag or the arrow keys
    pan it, and a tap or a click centers it there. */
export function ImageViewer({ image, isOpen, onOpenChange }: ImageViewerProps) {
	const [overlay, setOverlay] = useState<HTMLDivElement | null>(null);
	const { gestured, zoomBy } = useZoom(overlay);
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
							{/* Enabled at the ends too, so that the focus stays. */}
							<div className={styles.tools}>
								<IconButton
									label={t("imageViewer.zoomOut")}
									icon={<MinusIcon />}
									onPress={() => zoomBy(1 / ZOOM_STEP)}
								/>
								<IconButton
									label={t("imageViewer.zoomIn")}
									icon={<PlusIcon />}
									onPress={() => zoomBy(ZOOM_STEP)}
								/>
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
    zoomed, and what zooms it from a button. */
function useZoom(overlay: HTMLElement | null) {
	const gestured = useRef(false);
	const zoom = useRef<ReturnType<typeof attachZoom> | null>(null);
	useEffect(() => {
		if (!overlay) return;
		let current = true;
		import("./zoomGestures").then(({ attachZoom }) => {
			if (current) zoom.current = attachZoom(overlay, gestured);
		});
		return () => {
			current = false;
			zoom.current?.detach();
			zoom.current = null;
		};
	}, [overlay]);
	return {
		gestured,
		zoomBy: (factor: number) => zoom.current?.zoomBy(factor),
	};
}
