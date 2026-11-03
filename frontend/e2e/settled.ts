import { expect, type Page } from "@playwright/test";

/** Waits until no overlay is animating in, since axe blends the colors of an
 * overlay still fading in with the page behind it. React Aria keeps
 * `data-entering` until the enter animation ends, and the animation can start
 * a frame after the overlay is shown, when `getAnimations()` is still empty. */
export async function settled(page: Page): Promise<void> {
	await expect(page.locator("[data-entering]")).toHaveCount(0);
	await page.evaluate(() =>
		Promise.all(
			document.getAnimations().map((animation) => animation.finished),
		),
	);
}
