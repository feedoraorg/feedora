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
		background: string;
		disconnect(): void;
		/** Presses and releases `keysym` when `down` is left out. */
		sendKey(keysym: number, code: string | null, down?: boolean): void;
		focus(): void;
	}
}
