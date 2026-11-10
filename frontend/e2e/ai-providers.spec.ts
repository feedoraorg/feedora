import { expect, type Page, test } from "@playwright/test";
import type { Provider } from "../src/lib/apiTypes";
import { expectAccessibleInBothSchemes } from "./axe";
import { serveStatus } from "./status";

const PROBLEM = "application/problem+json";

const OPENAI: Provider = {
	id: 1,
	name: "OpenAI",
	base_url: "https://api.openai.com/v1",
	key_last4: "abcd",
	needs_key: false,
	used_by: [],
};
const LOCAL: Provider = {
	id: 2,
	name: "LM Studio",
	base_url: "http://192.168.1.20:1234/v1",
	key_last4: null,
	needs_key: true,
	used_by: [],
};

type Sent = { method: string; path: string; body: unknown };

/** Serves the providers as the server keeps them and records each change. A
    provider's test lists 12 models, or fails when it needs its key. */
async function serveProviders(page: Page, stored: Provider[] = []) {
	let providers = stored.map((provider) => ({ ...provider }));
	const sent: Sent[] = [];
	await page.route(
		(url) => url.pathname.startsWith("/api/providers"),
		(route) => {
			const request = route.request();
			const method = request.method();
			const path = new URL(request.url()).pathname;
			const body = request.postData() ? request.postDataJSON() : null;
			if (method !== "GET") sent.push({ method, path, body });
			const [, , , id, action] = path.split("/");
			const provider = providers.find((p) => p.id === Number(id));
			if (path === "/api/providers") return route.fulfill({ json: providers });
			if (!provider) return route.fulfill({ status: 404 });
			if (action === "test") {
				return provider.needs_key
					? route.fulfill({
							status: 409,
							contentType: PROBLEM,
							json: { code: "provider_needs_key", detail: "Enter it again." },
						})
					: route.fulfill({ json: { models: 12 } });
			}
			if (action === "key") {
				provider.key_last4 = null;
				provider.needs_key = false;
				return route.fulfill({ json: provider });
			}
			if (method === "PATCH") {
				Object.assign(provider, {
					name: body.name,
					base_url: body.base_url,
					...(body.api_key
						? { key_last4: body.api_key.slice(-4), needs_key: false }
						: {}),
				});
				return route.fulfill({ json: provider });
			}
			if (provider.used_by.length > 0) {
				return route.fulfill({
					status: 409,
					contentType: PROBLEM,
					json: { code: "provider_in_use", detail: "In use." },
				});
			}
			providers = providers.filter((p) => p !== provider);
			return route.fulfill({ status: 204 });
		},
	);
	return sent;
}

async function open(page: Page, stored: Provider[] = []) {
	await serveStatus(page);
	const sent = await serveProviders(page, stored);
	await page.goto("/settings#providers");
	const section = page.getByRole("region", { name: "AI providers" });
	await expect(section).toContainText("any OpenAI-compatible endpoint");
	return { sent, section };
}

test("each provider shows its key, and Test connection the models or the error", async ({
	page,
}) => {
	const { section } = await open(page, [OPENAI, LOCAL]);
	const [openai, local] = [
		section.getByRole("listitem").filter({ hasText: "OpenAI" }),
		section.getByRole("listitem").filter({ hasText: "LM Studio" }),
	];
	await expect(openai).toContainText("Key ••••abcd");
	await expect(local).toContainText("Re-enter key");

	await openai.getByRole("button", { name: "Test connection" }).click();
	await expect(openai.getByRole("status")).toHaveText("12 models");
	await local.getByRole("button", { name: "Test connection" }).click();
	await expect(local.getByRole("status")).toHaveText(
		"Enter this provider's key again.",
	);
	await expectAccessibleInBothSchemes(page, { screenshot: "providers" });
});

test("Delete asks first, and names the setting that still uses it", async ({
	page,
}) => {
	const { sent, section } = await open(page, [
		{ ...OPENAI, used_by: ["text"] },
		{ ...LOCAL, needs_key: false },
	]);
	const openai = section.getByRole("listitem").filter({ hasText: "OpenAI" });
	await openai.getByRole("button", { name: "Delete" }).click();
	let dialog = page.getByRole("alertdialog", { name: "Delete OpenAI?" });
	await dialog.getByRole("button", { name: "Delete" }).click();
	await expect(dialog.getByRole("alert")).toHaveText(
		"Text generation uses this provider. Choose another provider for it first.",
	);
	await expectAccessibleInBothSchemes(page, { screenshot: "in-use" });
	await dialog.getByRole("button", { name: "Cancel" }).click();
	await expect(dialog).toBeHidden();

	const local = section.getByRole("listitem").filter({ hasText: "LM Studio" });
	await local.getByRole("button", { name: "Delete" }).click();
	dialog = page.getByRole("alertdialog", { name: "Delete LM Studio?" });
	await dialog.getByRole("button", { name: "Delete" }).click();
	await expect(dialog).toBeHidden();
	await expect(section.getByRole("listitem")).toHaveCount(1);
	await expect(
		page.getByRole("heading", { name: "AI providers", level: 2 }),
	).toBeFocused();
	expect(sent.map(({ method, path }) => `${method} ${path}`)).toEqual([
		"DELETE /api/providers/1",
		"DELETE /api/providers/2",
	]);
});
