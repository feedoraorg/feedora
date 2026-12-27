// SPDX-License-Identifier: AGPL-3.0-only

/** How the image viewer shows its image: `scale` times its fitted size, moved
    by `x` and `y` px, with the transform's origin at its fitted top left. */
export type View = { scale: number; x: number; y: number };

export const FITTED: View = { scale: 1, x: 0, y: 0 };
export const MAX_SCALE = 4;

/** A point or a size, in px. */
export type Point = { x: number; y: number };

/** `view` zoomed by `factor`, between fitted and MAX_SCALE, keeping the image
    point that was under `at` (relative to the fitted top left) under `to`. */
export function zoomAt(view: View, factor: number, at: Point, to = at): View {
	const scale = Math.min(Math.max(view.scale * factor, 1), MAX_SCALE);
	const k = scale / view.scale;
	return {
		scale,
		x: to.x - (at.x - view.x) * k,
		y: to.y - (at.y - view.y) * k,
	};
}

/** `view` with its offset kept within the screen, for an image fitted at
    `box` (its top left and size): an image larger than the screen covers it,
    one smaller stays centered. */
export function within(
	view: View,
	box: Point & { width: number; height: number },
	screen: { width: number; height: number },
): View {
	const axis = (offset: number, start: number, size: number, room: number) => {
		const scaled = size * view.scale;
		if (scaled <= room) return (room - scaled) / 2 - start;
		return Math.min(Math.max(offset, room - scaled - start), -start);
	};
	return {
		scale: view.scale,
		x: axis(view.x, box.x, box.width, screen.width),
		y: axis(view.y, box.y, box.height, screen.height),
	};
}
