// SPDX-License-Identifier: AGPL-3.0-only

import { expect, type Page, test, type WebSocketRoute } from "@playwright/test";
import type { SigningIn } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { serveStatus } from "./status";

const WIDTH = 1280;
const HEIGHT = 800;

/** x11vnc behind the view relay: the RFB 3.8 handshake without security
    and one picture of a sign-in form. */
function fakeScreen(ws: WebSocketRoute) {
	let step: "version" | "security" | "init" | "messages" = "version";
	let buffer = Buffer.alloc(0);
	let drawn = false;
	ws.send(Buffer.from("RFB 003.008\n"));
	ws.onMessage((message) => {
		buffer = Buffer.concat([buffer, Buffer.from(message)]);
		for (;;) {
			if (step === "version") {
				if (buffer.length < 12) return;
				buffer = buffer.subarray(12);
				step = "security";
				// One security type: None.
				ws.send(Buffer.from([1, 1]));
			} else if (step === "security") {
				if (buffer.length < 1) return;
				buffer = buffer.subarray(1);
				step = "init";
				ws.send(Buffer.alloc(4));
			} else if (step === "init") {
				if (buffer.length < 1) return;
				buffer = buffer.subarray(1);
				step = "messages";
				ws.send(serverInit());
			} else {
				const length = messageLength(buffer);
				if (length === null || buffer.length < length) return;
				if (buffer[0] === 3 && !drawn) {
					drawn = true;
					ws.send(picture());
				}
				buffer = buffer.subarray(length);
			}
		}
	});
}

function messageLength(buffer: Buffer): number | null {
	if (buffer.length < 4) return null;
	switch (buffer[0]) {
		case 0:
			return 20;
		case 2:
			return 4 + 4 * buffer.readUInt16BE(2);
		case 3:
			return 10;
		case 4:
			return 8;
		case 5:
			return 6;
		case 6:
			return buffer.length < 8 ? null : 8 + Math.abs(buffer.readInt32BE(4));
		default:
			throw new Error(`message ${buffer[0]}`);
	}
}

function serverInit(): Buffer {
	const name = Buffer.from("browser");
	const init = Buffer.alloc(24);
	init.writeUInt16BE(WIDTH, 0);
	init.writeUInt16BE(HEIGHT, 2);
	// 32 bits per pixel, depth 24, little-endian, true colour, 8 bits each.
	init.set([32, 24, 0, 1], 4);
	init.writeUInt16BE(255, 8);
	init.writeUInt16BE(255, 10);
	init.writeUInt16BE(255, 12);
	init.set([16, 8, 0], 14);
	init.writeUInt32BE(name.length, 20);
	return Buffer.concat([init, name]);
}

/** A page with a sign-in box and its button, as raw pixels in noVNC's own
    format (red, green, blue, padding). */
function picture(): Buffer {
	const header = Buffer.alloc(16);
	header.writeUInt16BE(1, 2);
	header.writeUInt16BE(WIDTH, 8);
	header.writeUInt16BE(HEIGHT, 10);
	const pixels = Buffer.alloc(WIDTH * HEIGHT * 4);
	const box = (x: number, y: number, w: number, h: number, rgb: number[]) => {
		for (let row = y; row < y + h; row++)
			for (let col = x; col < x + w; col++)
				pixels.set(rgb, (row * WIDTH + col) * 4);
	};
	box(0, 0, WIDTH, HEIGHT, [250, 250, 250]);
	box(0, 0, WIDTH, 56, [255, 69, 0]);
	box(440, 200, 400, 360, [255, 255, 255]);
	box(480, 260, 320, 44, [230, 230, 230]);
	box(480, 330, 320, 44, [230, 230, 230]);
	box(480, 440, 320, 48, [0, 121, 211]);
	return Buffer.concat([header, pixels]);
}

type Served = {
	started: string[];
	ended: number;
	/** What the Type or paste box sent, each time. */
	typed: string[];
	/** What the browser's clipboard holds. */
	clipboard: string;
	/** Ends the sign-in as its time limit does: the relay closes. */
	expire: () => Promise<void>;
};

/** The sign-in routes as the backend answers them, `open` the sign-in
    open before the page loads, and the view's fake screen. */
function serveAccount(page: Page) {
	return page.route("/api/account", (route) =>
		route.fulfill({ json: { username: "Reader" } }),
	);
}

async function serve(
	page: Page,
	{
		open = null,
		start = "open",
		done = 204,
	}: {
		open?: SigningIn | null;
		start?: "open" | "busy";
		done?: number;
	} = {},
): Promise<Served> {
	let current = open;
	let view: WebSocketRoute | null = null;
	const served: Served = {
		started: [],
		ended: 0,
		typed: [],
		clipboard: "",
		expire: async () => {
			current = null;
			await view?.close();
		},
	};
	await serveStatus(page, { browser: current ? "signing_in" : "ready" });
	// Settings › Account & sign-ins shows the browser with the account.
	await serveAccount(page);
	await page.route("/api/browser/sign-in", (route) => {
		if (route.request().method() === "GET")
			return route.fulfill({ json: { sign_in: current } });
		served.started.push(route.request().postDataJSON().url);
		if (start === "busy")
			return route.fulfill({
				status: 409,
				contentType: "application/problem+json",
				json: { status: 409, code: "browser_busy", detail: "Busy" },
			});
		current = {
			url: "https://reddit.com",
			expires_at: new Date(Date.now() + 15 * 60_000).toISOString(),
		};
		return route.fulfill({ status: 201, json: current });
	});
	await page.route("/api/browser/sign-in/done", async (route) => {
		served.ended += 1;
		if (done !== 204)
			return route.fulfill({
				status: done,
				contentType: "application/problem+json",
				json: { status: done, code: "browser_unreachable", detail: "No" },
			});
		// The session ends, which closes the view, before the answer comes.
		await served.expire();
		return route.fulfill({ status: 204 });
	});
	await page.route("/api/browser/sign-in/type", (route) => {
		served.typed.push(route.request().postDataJSON().text);
		return route.fulfill({ status: 204 });
	});
	await page.route("/api/browser/sign-in/copied", (route) =>
		route.fulfill({ json: { text: served.clipboard } }),
	);
	await page.routeWebSocket("/api/browser/view", (ws) => {
		view = ws;
		fakeScreen(ws);
	});
	// noVNC looks for a socket's members on its class's own prototype, where
	// Playwright's stand-in for WebSocket doesn't define them: they are copied
	// there from further up.
	await page.addInitScript(() => {
		const own = WebSocket.prototype;
		for (const name of [
			"send",
			"close",
			"binaryType",
			"onerror",
			"onmessage",
			"onopen",
			"onclose",
			"protocol",
			"readyState",
		]) {
			if (Object.hasOwn(own, name)) continue;
			for (
				let up = Object.getPrototypeOf(own);
				up;
				up = Object.getPrototypeOf(up)
			) {
				const member = Object.getOwnPropertyDescriptor(up, name);
				if (member) {
					Object.defineProperty(own, name, member);
					break;
				}
			}
		}
	});
	return served;
}

test("a sign-in shows the browser's window until Done", async ({
	page,
	isMobile,
}) => {
	const served = await serve(page);
	await page.goto("/sign-in?url=reddit.com");
	await expect(
		page.getByRole("heading", { name: "Sign in to a site" }),
	).toBeVisible();
	await expect(page.getByText("reddit.com", { exact: true })).toBeVisible();
	await expect(page.getByText(/^1[45]:\d\d left$/)).toBeVisible();
	const screen = page.getByRole("application", {
		name: "The signed-in browser's window",
	});
	await expect(screen.locator("canvas")).toBeVisible();
	// Whole on a wide screen, keeping its shape; at its own size on a phone.
	const actualSize = page.getByRole("switch", { name: "Actual size" });
	if (isMobile) await expect(actualSize).toBeChecked();
	else await expect(actualSize).not.toBeChecked();
	if (!isMobile) {
		const box = await screen.boundingBox();
		expect(box && box.width / box.height).toBeCloseTo(1.6, 1);
	}
	expect(served.started).toEqual(["reddit.com"]);
	await expectAccessibleInBothSchemes(page, {
		screenshot: isMobile ? "sign-in-phone" : "sign-in-desktop",
	});

	await page.getByRole("button", { name: "Done" }).click();
	await expect(page).toHaveURL(/\/settings#browser$/);
	await expect(page.getByText("The sign-in ended.")).toBeVisible();
	expect(served.ended).toBe(1);
});

test("Actual size draws the window at its own size, or whole", async ({
	page,
	isMobile,
}) => {
	await serve(page);
	await page.goto("/sign-in?url=reddit.com");
	const screen = page.getByRole("application", {
		name: "The signed-in browser's window",
	});
	const canvas = screen.locator("canvas");
	await expect(canvas).toBeVisible();
	// The canvas's drawn width over its own pixels: 1 at the window's size.
	const scale = () =>
		canvas.evaluate(
			(element: HTMLCanvasElement) =>
				element.getBoundingClientRect().width / element.width,
		);

	const actualSize = page.getByRole("switch", { name: "Actual size" });
	// On at first on a phone; its label pressed as a person does.
	if (!isMobile) await page.getByText("Actual size", { exact: true }).click();
	await expect(actualSize).toBeChecked();
	await expect.poll(scale).toBeCloseTo(1, 2);
	// noVNC's own box, around the canvas.
	const view = canvas.locator("..");
	const scrolls = () =>
		view.evaluate(
			(element) =>
				element.scrollWidth > element.clientWidth &&
				element.scrollHeight > element.clientHeight,
		);
	if (isMobile) {
		// A touch screen drags the view: its touches all go to the window.
		await expect(page.getByText(/^Drag to move the view/)).toBeVisible();
		expect(await scrolls()).toBe(false);
	} else {
		// A mouse scrolls it, with scrollbars, and a drag selects in it.
		await expect(page.getByText(/^Scroll the view/)).toBeVisible();
		await page.setViewportSize({ width: 1000, height: 700 });
		await expect.poll(scrolls).toBe(true);
		await view.evaluate((element) => element.scrollTo(200, 100));
		expect(await view.evaluate((e) => [e.scrollLeft, e.scrollTop])).toEqual([
			200, 100,
		]);
	}
	await expectAccessibleInBothSchemes(page, {
		screenshot: isMobile ? "sign-in-actual-phone" : "sign-in-actual-desktop",
	});

	await page.getByText("Actual size", { exact: true }).click();
	await expect(actualSize).not.toBeChecked();
	await expect(page.getByText(/^Drag to move the view/)).toHaveCount(0);
	await expect(page.getByText(/^Scroll the view/)).toHaveCount(0);
	// Whole: the 1,280 pixels in the view's width, the border aside.
	const width = ((await screen.boundingBox())?.width ?? 0) - 2;
	await expect.poll(scale).toBeCloseTo(width / 1280, 2);
});

test("the Type or paste box types any character into the window", async ({
	page,
}) => {
	const served = await serve(page);
	await page.goto("/sign-in?url=reddit.com");
	await expect(page.getByRole("application").locator("canvas")).toBeVisible();
	const type = page.getByRole("textbox", { name: "Type or paste" });
	// As a password pasted from the device's clipboard.
	await type.fill("Ab é€ ż 中文 😀");
	await page.getByRole("button", { name: "Send" }).click();
	await expect(type).toHaveValue("");
	expect(served.typed).toEqual(["Ab é€ ż 中文 😀"]);
});

test("a window closed meanwhile keeps what was typed", async ({ page }) => {
	await serve(page);
	await page.route("/api/browser/sign-in/type", (route) =>
		route.fulfill({
			status: 409,
			contentType: "application/problem+json",
			json: {
				status: 409,
				code: "window_closed",
				detail: "The window closed meanwhile. Try again.",
			},
		}),
	);
	await page.goto("/sign-in?url=reddit.com");
	const type = page.getByRole("textbox", { name: "Type or paste" });
	await type.fill("secret");
	await page.getByRole("button", { name: "Send" }).click();
	await expect(
		page.getByText("The window closed meanwhile. Try again."),
	).toBeVisible();
	await expect(type).toHaveValue("secret");
});

test("Copy from window puts what the window copied in the device's clipboard", async ({
	page,
	context,
	isMobile,
}) => {
	await context.grantPermissions(["clipboard-read", "clipboard-write"]);
	const served = await serve(page);
	await page.goto("/sign-in?url=reddit.com");
	await expect(page.getByRole("application").locator("canvas")).toBeVisible();
	const copy = page.getByRole("button", { name: "Copy from window" });
	// One row: the field, Send and Copy from window.
	const field = await page
		.getByRole("textbox", { name: "Type or paste" })
		.boundingBox();
	const button = await copy.boundingBox();
	if (!isMobile && field && button) {
		expect(button.y).toBeLessThan(field.y + field.height);
		expect(field.y).toBeLessThan(button.y + button.height);
	}

	// Never put in the device's clipboard by itself.
	await page.evaluate(() => navigator.clipboard.writeText("before"));
	await copy.click();
	await expect(
		page.getByText("Nothing is selected or copied in the window."),
	).toBeVisible();
	expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
		"before",
	);

	served.clipboard = "l’œuvre — 中文 😀";
	await copy.click();
	await expect(page.getByText("Copied to this device")).toBeVisible();
	expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
		"l’œuvre — 中文 😀",
	);
	// The text shows only when it can't be put there.
	await expect(
		page.getByRole("textbox", { name: "Copied in the window" }),
	).toHaveCount(0);
	await copy.scrollIntoViewIfNeeded();
	await expectAccessibleInBothSchemes(page, {
		screenshot: isMobile ? "sign-in-copied-phone" : "sign-in-copied-desktop",
	});
});

test("a device clipboard that can't be written shows the text to copy by hand", async ({
	page,
}) => {
	const served = await serve(page);
	served.clipboard = "482913\nsecond line";
	await page.addInitScript(() => {
		Object.defineProperty(navigator, "clipboard", { value: undefined });
	});
	await page.goto("/sign-in?url=reddit.com");
	await expect(page.getByRole("application").locator("canvas")).toBeVisible();
	await page.getByRole("button", { name: "Copy from window" }).click();
	const copied = page.getByRole("textbox", { name: "Copied in the window" });
	await expect(copied).toHaveValue("482913\nsecond line");
	await expect(copied).toHaveAttribute("readonly");
	// Selected, to copy at once.
	await expect(copied).toBeFocused();
});

test("a sign-in already open shows again, without opening another", async ({
	page,
}) => {
	const served = await serve(page, {
		open: {
			url: "https://x.com/login",
			expires_at: new Date(Date.now() + 5 * 60_000).toISOString(),
		},
	});
	await page.goto("/sign-in?url=reddit.com");
	await expect(page.getByText("x.com", { exact: true })).toBeVisible();
	await expect(page.getByText(/^[45]:\d\d left$/)).toBeVisible();
	expect(served.started).toEqual([]);
});

test("a busy browser says so", async ({ page }) => {
	await serve(page, { start: "busy" });
	await page.goto("/sign-in?url=reddit.com");
	await expect(page.getByRole("alert")).toHaveText(
		"A sign-in is open in the signed-in browser. Try again once it ends.",
	);
	await page.getByRole("button", { name: "Back to Settings" }).click();
	await expect(page).toHaveURL(/\/settings#browser$/);
});

test("a sign-in that ends by itself says so", async ({ page }) => {
	const served = await serve(page);
	await page.goto("/sign-in?url=reddit.com");
	await expect(page.getByRole("application").locator("canvas")).toBeVisible();
	await served.expire();
	await expect(
		page.getByRole("status").filter({ hasText: "15 minutes at most" }),
	).toBeVisible();
});

test("Done that fails keeps the window and says why", async ({ page }) => {
	const served = await serve(page, { done: 503 });
	await page.goto("/sign-in?url=reddit.com");
	await expect(page.getByRole("application").locator("canvas")).toBeVisible();
	await page.getByRole("button", { name: "Done" }).click();
	await expect(
		page.getByText("The signed-in browser isn't reachable."),
	).toBeVisible();
	await expect(page).toHaveURL(/\/sign-in\?url=reddit.com$/);
	await expect(page.getByRole("button", { name: "Done" })).toBeEnabled();
	expect(served.ended).toBe(1);
});

test("F6 leaves the window, which takes every other key", async ({
	page,
	isMobile,
}) => {
	test.skip(isMobile, "A keyboard's key");
	await serve(page);
	await page.goto("/sign-in?url=reddit.com");
	const canvas = page.getByRole("application").locator("canvas");
	await canvas.click();
	await page.keyboard.press("Tab");
	await expect(canvas).toBeFocused();
	await page.keyboard.press("F6");
	await expect(page.getByRole("button", { name: "Done" })).toBeFocused();
});

test("Settings sign in to a site, and out of every one", async ({
	page,
	isMobile,
}) => {
	await serve(page);
	const signedOut: string[] = [];
	await page.route("/api/browser/sign-out-all", (route) => {
		signedOut.push(route.request().method());
		return route.fulfill({ status: 204 });
	});
	await page.goto("/settings#browser");
	// In Account & sign-ins, scrolled into view (product §9).
	const section = page
		.getByRole("region", { name: "Account & sign-ins", exact: true })
		.getByRole("region", { name: "Signed-in browser" });
	await expect(section).toBeInViewport();
	await section
		.getByRole("textbox", { name: "Site address" })
		.fill("reddit.com");
	await section.scrollIntoViewIfNeeded();
	await expectAccessibleInBothSchemes(page, {
		include: 'section:has(input[placeholder="example.com"])',
		screenshot: isMobile
			? "settings-browser-phone"
			: "settings-browser-desktop",
	});

	await section.getByRole("button", { name: "Sign out of every site" }).click();
	const confirm = page.getByRole("alertdialog", {
		name: "Sign out of every site?",
	});
	await expect(confirm).toHaveAccessibleDescription(
		/^The browser forgets every site's sign-in\./,
	);
	await confirm.getByRole("button", { name: "Sign out of every site" }).click();
	await expect(page.getByText("Signed out of every site.")).toBeVisible();
	expect(signedOut).toEqual(["POST"]);
	await section.getByRole("button", { name: "Sign in" }).click();
	await expect(page).toHaveURL("/sign-in?url=reddit.com");
	await expect(page.getByRole("application")).toBeVisible();
});

test("without the browser, Settings show nothing of it", async ({ page }) => {
	await serveStatus(page);
	await serveAccount(page);
	await page.goto("/settings#account");
	await expect(
		page.getByRole("heading", { name: "Published feeds" }),
	).toBeVisible();
	await expect(page.getByText("Signed-in browser")).toHaveCount(0);
});

test("a browser that doesn't answer says so where System links to", async ({
	page,
	isMobile,
}) => {
	await serveStatus(page, { browser: "unreachable" });
	await serveAccount(page);
	await page.goto("/settings#browser");
	const section = page
		.getByRole("region", { name: "Account & sign-ins", exact: true })
		.getByRole("region", { name: "Signed-in browser" });
	await expect(section).toBeInViewport();
	await expect(section).toContainText("Signed-in browser not reachable");
	await expect(section).toContainText("docker compose ps");
	await expect(section.getByRole("textbox")).toHaveCount(0);
	await expect(section.getByRole("button")).toHaveCount(0);
	await expectAccessibleInBothSchemes(page, {
		include: "main",
		screenshot: isMobile
			? "settings-browser-unreachable-phone"
			: "settings-browser-unreachable-desktop",
	});
});

test("while a sign-in is open, Settings show it again", async ({ page }) => {
	await serve(page, {
		open: {
			url: "https://x.com/login",
			expires_at: new Date(Date.now() + 5 * 60_000).toISOString(),
		},
	});
	await page.route("/api/browser/sign-out-all", (route) =>
		route.fulfill({
			status: 409,
			contentType: "application/problem+json",
			json: { status: 409, code: "browser_busy", detail: "Busy" },
		}),
	);
	await page.goto("/settings#browser");
	const section = page.getByRole("region", { name: "Signed-in browser" });
	await expect(section.getByRole("textbox")).toHaveCount(0);
	await section.getByRole("button", { name: "Sign out of every site" }).click();
	const confirm = page.getByRole("alertdialog");
	await confirm.getByRole("button", { name: "Sign out of every site" }).click();
	await expect(
		confirm.getByText(
			"A sign-in is open in the signed-in browser. Try again once it ends.",
		),
	).toBeVisible();
	await confirm.getByRole("button", { name: "Cancel" }).click();
	await section.getByRole("button", { name: "Show it" }).click();
	await expect(page).toHaveURL("/sign-in");
	await expect(page.getByText("x.com", { exact: true })).toBeVisible();
});
