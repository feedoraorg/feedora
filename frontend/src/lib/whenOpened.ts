// SPDX-License-Identifier: AGPL-3.0-only

import { type ComponentType, lazy } from "react";

/** A part loaded when it opens, as it isn't on the first screen; `Failed`
    stands in for it when its module can't load, where the failed import
    would leave the whole app blank. */
export function whenOpened<Props>(
	load: () => Promise<ComponentType<Props>>,
	Failed: ComponentType<Props>,
) {
	return lazy(() =>
		load().then(
			(Part) => ({ default: Part }),
			() => ({ default: Failed }),
		),
	);
}
