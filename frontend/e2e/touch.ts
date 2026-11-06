import type { Locator, Page } from "@playwright/test";

/** Drags a finger across `target` from its middle, by `dx` and `dy`, in
    small steps as a hand does. Chromium's touch input, so that the page
    gets real touch pointer events and the browser scrolls as it would. */
export async function drag(page: Page, target: Locator, dx: number, dy = 0) {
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
	await touch.send("Input.dispatchTouchEvent", {
		type: "touchEnd",
		touchPoints: [],
	});
	await touch.detach();
}
