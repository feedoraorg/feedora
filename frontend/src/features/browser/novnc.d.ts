// SPDX-License-Identifier: AGPL-3.0-only

// The part of noVNC's client (`@novnc/novnc`, core/rfb.js) the Sign in page
// uses: the package ships no types.
declare module "@novnc/novnc" {
	export default class RFB extends EventTarget {
		constructor(
			target: HTMLElement,
			url: string,
			options?: { shared?: boolean; wsProtocols?: string[] },
		);
		/** Fits the remote screen to the element, keeping its proportions. */
		scaleViewport: boolean;
		/** Draws the part of the remote screen the element holds, at 1:1. */
		clipViewport: boolean;
		/** A drag moves the clipped view instead of reaching the screen. */
		dragViewport: boolean;
		background: string;
		disconnect(): void;
		focus(): void;
	}
}
