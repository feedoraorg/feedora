// SPDX-License-Identifier: AGPL-3.0-only

import type { Page } from "@playwright/test";

/** Waits until no overlay is animating in, since axe blends the colors of an
 * overlay still fading in with the page behind it.
 *
 * React Aria keeps `data-entering` until the enter animation ends, and the
 * animation can start a frame after the overlay is shown, when
 * `getAnimations()` is still empty. On touch screens a modal also waits a few
 * frames after it mounts before it shows (in case a focused field opens the
 * on-screen keyboard), hidden meanwhile by inline styles (among them a
 * transparent `mask-image`, which visually hidden text does not use) and
 * without `data-entering`.
 *
 * Animations that follow the scroll (the phone's top bar) never finish, so
 * only those that run in time count. */
export async function settled(page: Page): Promise<void> {
	await page.waitForFunction(
		() =>
			!document.querySelector("[data-entering]") &&
			!Array.from(
				document.querySelectorAll<HTMLElement>("[style]"),
				(element) => element.style.maskImage,
			).some((mask) => mask.includes("rgba(0, 0, 0, 0)")),
		undefined,
		{ polling: "raf" },
	);
	await page.evaluate(() =>
		Promise.all(
			document
				.getAnimations()
				.filter((animation) => animation.timeline instanceof DocumentTimeline)
				.map((animation) => animation.finished),
		),
	);
}
