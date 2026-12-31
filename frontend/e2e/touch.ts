// SPDX-License-Identifier: AGPL-3.0-only

import type { Locator, Page } from "@playwright/test";

/** Drags a finger across `target` from its middle, by `dx` and `dy`, in
    small steps as a hand does, then runs `held` before letting go. Chromium's touch input, so that the page
    gets real touch pointer events and the browser scrolls as it would. */
export async function drag(
	page: Page,
	target: Locator,
	dx: number,
	dy = 0,
	held = async () => {},
) {
	const box = await target.boundingBox();
	if (!box) throw new Error("not visible");
	const x = box.x + box.width / 2;
	const y = box.y + box.height / 2;
	const touch = await page.context().newCDPSession(page);
	const at = (step: number) => [{ x: x + dx * step, y: y + dy * step }];
	await touch.send("Input.dispatchTouchEvent", {
		type: "touchStart",
		touchPoints: at(0),
	});
	for (let step = 1; step <= 12; step++) {
		await touch.send("Input.dispatchTouchEvent", {
			type: "touchMove",
			touchPoints: at(step / 12),
		});
	}
	await held();
	await touch.send("Input.dispatchTouchEvent", {
		type: "touchEnd",
		touchPoints: [],
	});
	await touch.detach();
}

/** Pinches two fingers on `target`'s middle, from `from` px apart to `to`,
    side by side, in small steps; `first` is the one that lands first. Chromium's touch input, so that the browser
    zooms the page unless the app takes the gesture. */
export async function pinch(
	page: Page,
	target: Locator,
	from: number,
	to: number,
	first: "left" | "right" = "left",
) {
	const box = await target.boundingBox();
	if (!box) throw new Error("not visible");
	const x = box.x + box.width / 2;
	const y = box.y + box.height / 2;
	const touch = await page.context().newCDPSession(page);
	const at = (step: number) => {
		const half = (from + (to - from) * step) / 2;
		const fingers = [
			{ x: x - half, y, id: 0 },
			{ x: x + half, y, id: 1 },
		];
		return first === "left" ? fingers : fingers.reverse();
	};
	for (const touchPoints of [at(0).slice(0, 1), at(0)])
		await touch.send("Input.dispatchTouchEvent", {
			type: "touchStart",
			touchPoints,
		});
	for (let step = 1; step <= 12; step++) {
		await touch.send("Input.dispatchTouchEvent", {
			type: "touchMove",
			touchPoints: at(step / 12),
		});
	}
	await touch.send("Input.dispatchTouchEvent", {
		type: "touchEnd",
		touchPoints: [],
	});
	await touch.detach();
}

/** Taps `target` twice at `at`, a point within it as fractions of its width
    and height, the second tap `gap` ms after the first finger lifts.
    Chromium's touch input, as `drag`. */
export async function doubleTap(
	page: Page,
	target: Locator,
	at = { x: 0.5, y: 0.5 },
	gap = 100,
) {
	const box = await target.boundingBox();
	if (!box) throw new Error("not visible");
	const point = [{ x: box.x + box.width * at.x, y: box.y + box.height * at.y }];
	const touch = await page.context().newCDPSession(page);
	for (const wait of [gap, 0]) {
		await touch.send("Input.dispatchTouchEvent", {
			type: "touchStart",
			touchPoints: point,
		});
		await touch.send("Input.dispatchTouchEvent", {
			type: "touchEnd",
			touchPoints: [],
		});
		if (wait) await page.waitForTimeout(wait);
	}
	await touch.detach();
}
