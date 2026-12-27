// SPDX-License-Identifier: AGPL-3.0-only

import { startTransition, useState } from "react";

/** The open state of an overlay with a trigger, changed in a transition, so
    that the press or key that opens or closes it paints before the overlay
    renders (architecture §14). `onOpenChange` hears of each change at once.
    Controlled overlays get the same through `useDeferredValue(isOpen)`. */
export function useOpenState(onOpenChange?: (isOpen: boolean) => void) {
	const [isOpen, setOpen] = useState(false);
	return {
		isOpen,
		onOpenChange: (open: boolean) => {
			onOpenChange?.(open);
			startTransition(() => setOpen(open));
		},
	};
}
