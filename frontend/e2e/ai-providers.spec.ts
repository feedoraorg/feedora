// SPDX-License-Identifier: AGPL-3.0-only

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
	let nextId = 10;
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
			if (path === "/api/providers" && method === "POST") {
				const created: Provider = {
					id: nextId++,
					name: body.name,
					base_url: body.base_url,
					key_last4: body.api_key ? body.api_key.slice(-4) : null,
					needs_key: false,
					used_by: [],
				};
				providers.push(created);
				return route.fulfill({ status: 201, json: created });
			}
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

test("Add provider sent empty shows its first mistake, on a short screen too", async ({
	page,
}) => {
	const { sent, section } = await open(page);
	await page.setViewportSize({ width: 360, height: 320 });
	await section.getByRole("button", { name: "Add provider" }).click();
	const dialog = page.getByRole("dialog", { name: "Add provider" });
	const add = dialog.getByRole("button", { name: "Add provider" });
	const name = dialog.getByLabel("Name");
	await add.press("Enter");
	await expect(name).toBeFocused();
	await expect(name).toHaveAccessibleDescription(/./);
	// Above the dialog's buttons, which stay at its bottom.
	const message = dialog.getByText("Enter a name.");
	await expect(message).toBeVisible();
	const box = await message.boundingBox();
	const top = (await add.boundingBox())?.y ?? 0;
	expect((box?.y ?? 0) + (box?.height ?? 0)).toBeLessThanOrEqual(top);

	await name.fill("Mine");
	await add.press("Enter");
	await expect(dialog.getByLabel("Base URL")).toBeFocused();
	expect(sent).toEqual([]);
});

test("a preset fills the name and base URL, and a Local one selects the host", async ({
	page,
}) => {
	const { sent, section } = await open(page);
	await expect(section).toContainText("No provider yet.");
	await section.getByRole("button", { name: "Add provider" }).click();
	const dialog = page.getByRole("dialog", { name: "Add provider" });

	await dialog.getByRole("button", { name: /Preset/ }).click();
	const list = page.getByRole("listbox");
	await expect(list.getByRole("presentation")).toHaveText([
		"Cloud",
		"Local",
		"Other",
	]);
	await expect(list.getByRole("option")).toHaveText([
		"Anthropic",
		"Google Gemini",
		"OpenAI",
		"OpenRouter",
		"LM Studio",
		"Ollama",
		"Custom",
	]);
	await expectAccessibleInBothSchemes(page, { screenshot: "presets" });
	await list.getByRole("option", { name: "Ollama" }).click();

	const url = dialog.getByLabel("Base URL");
	await expect(dialog.getByLabel("Name")).toHaveValue("Ollama");
	await expect(url).toHaveValue("http://<host>:11434/v1");
	await expect(url).toBeFocused();
	expect(
		await url.evaluate((input: HTMLInputElement) =>
			input.value.slice(input.selectionStart ?? 0, input.selectionEnd ?? 0),
		),
	).toBe("<host>");

	// Not sent while <host> is left in.
	await dialog.getByRole("button", { name: "Add provider" }).click();
	await expect(dialog.getByText("Replace <host> with")).toBeVisible();
	expect(sent).toEqual([]);
	await expectAccessibleInBothSchemes(page, { screenshot: "add" });

	await url.fill("http://192.168.1.20:11434/v1");
	await dialog.getByRole("button", { name: "Add provider" }).click();
	await expect(dialog).toBeHidden();
	const card = section.getByRole("listitem");
	await expect(card).toContainText("Ollama");
	await expect(card).toContainText("http://192.168.1.20:11434/v1");
	await expect(card).toContainText("No key");
	// The new provider is tested at once, so that its models can be chosen.
	await expect(card.getByRole("status")).toContainText("12 models");
	await expect(card.getByRole("link", { name: "AI models" })).toHaveAttribute(
		"href",
		"/settings#models",
	);
	expect(sent).toEqual([
		{
			method: "POST",
			path: "/api/providers",
			body: { name: "Ollama", base_url: "http://192.168.1.20:11434/v1" },
		},
		{ method: "POST", path: "/api/providers/10/test", body: null },
	]);
});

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
	await expect(openai.getByRole("status")).toHaveText("12 models · AI models");
	await local.getByRole("button", { name: "Test connection" }).click();
	await expect(local.getByRole("status")).toHaveText(
		"Enter this provider's key again.",
	);
	await expectAccessibleInBothSchemes(page, { screenshot: "providers" });
});

test("Edit keeps the key, replaces it, or removes it", async ({ page }) => {
	const { sent, section } = await open(page, [OPENAI]);
	const card = section.getByRole("listitem");
	await card.getByRole("button", { name: "Edit" }).click();
	let dialog = page.getByRole("dialog", { name: "Edit OpenAI" });
	await expect(dialog.getByLabel("Name")).toBeFocused();
	await expect(dialog.getByRole("group", { name: "API key" })).toContainText(
		"Key ••••abcd",
	);
	await expectAccessibleInBothSchemes(page, { screenshot: "edit" });
	await dialog.getByRole("button", { name: "Replace" }).click();
	await expect(dialog.getByLabel("API key")).toBeFocused();
	await dialog.getByLabel("API key").fill("sk-new-wxyz");
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(dialog).toBeHidden();
	await expect(card).toContainText("Key ••••wxyz");
	// A new key is tested at once.
	await expect(card.getByRole("status")).toContainText("12 models");

	await card.getByRole("button", { name: "Edit" }).click();
	dialog = page.getByRole("dialog", { name: "Edit OpenAI" });
	await dialog.getByRole("button", { name: "Remove" }).click();
	await expect(dialog).toContainText("The key is removed when you save.");
	// Keep key undoes it, and Remove comes back where the focus is.
	await dialog.getByRole("button", { name: "Keep key" }).click();
	await expect(dialog.getByRole("button", { name: "Remove" })).toBeFocused();
	await dialog.getByRole("button", { name: "Remove" }).click();
	await expect(dialog.getByRole("button", { name: "Keep key" })).toBeFocused();
	await dialog.getByLabel("Name").fill("OpenAI work");
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(dialog).toBeHidden();
	await expect(card).toContainText("No key");
	await expect(card.getByRole("status")).toContainText("12 models");

	// A new name alone needs no new test.
	await card.getByRole("button", { name: "Edit" }).click();
	dialog = page.getByRole("dialog", { name: "Edit OpenAI work" });
	await dialog.getByLabel("Name").fill("OpenAI");
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(dialog).toBeHidden();
	await expect(card).toContainText("OpenAI");

	const base_url = OPENAI.base_url;
	const test = { method: "POST", path: "/api/providers/1/test", body: null };
	expect(sent).toEqual([
		{
			method: "PATCH",
			path: "/api/providers/1",
			body: { name: "OpenAI", base_url, api_key: "sk-new-wxyz" },
		},
		test,
		{
			method: "PATCH",
			path: "/api/providers/1",
			body: { name: "OpenAI work", base_url },
		},
		{ method: "DELETE", path: "/api/providers/1/key", body: null },
		test,
		{
			method: "PATCH",
			path: "/api/providers/1",
			body: { name: "OpenAI", base_url },
		},
	]);
});

test("a new server's address asks for its key", async ({ page }) => {
	const { sent, section } = await open(page, [OPENAI]);
	await section.getByRole("button", { name: "Edit" }).click();
	const dialog = page.getByRole("dialog", { name: "Edit OpenAI" });
	const url = dialog.getByLabel("Base URL");
	// Another path of the same server keeps the key.
	await url.fill("https://api.openai.com/v2");
	await expect(dialog.getByRole("group", { name: "API key" })).toContainText(
		"Key ••••abcd",
	);
	await url.fill("https://api.example.com/v1");
	await expect(url).toBeFocused();
	const asked = dialog.getByText(
		"This address is another server's, so the stored key is removed",
	);
	await expect(asked).toBeVisible();
	// Replace pressed first says it too.
	await url.fill("https://api.openai.com/v1");
	await dialog.getByRole("button", { name: "Replace" }).click();
	await expect(dialog.getByLabel("API key")).toBeFocused();
	await expect(asked).toBeHidden();
	await url.fill("https://api.example.com/v1");
	await expect(asked).toBeVisible();
	await expectAccessibleInBothSchemes(page, { screenshot: "new-server" });
	await dialog.getByLabel("API key").fill("sk-other-wxyz");
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(dialog).toBeHidden();
	await expect(section.getByRole("listitem")).toContainText("Key ••••wxyz");
	expect(sent[0]).toEqual({
		method: "PATCH",
		path: "/api/providers/1",
		body: {
			name: "OpenAI",
			base_url: "https://api.example.com/v1",
			api_key: "sk-other-wxyz",
		},
	});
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
	await expect(dialog).toHaveAccessibleDescription(
		"Feedora forgets its address and its key.",
	);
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
		section.getByRole("button", { name: "Add provider" }),
	).toBeFocused();
	expect(sent.map(({ method, path }) => `${method} ${path}`)).toEqual([
		"DELETE /api/providers/1",
		"DELETE /api/providers/2",
	]);
});

test("a key to re-enter can be replaced or removed", async ({ page }) => {
	const { sent, section } = await open(page, [LOCAL]);
	const card = section.getByRole("listitem");
	await card.getByRole("button", { name: "Edit" }).click();
	const dialog = page.getByRole("dialog", { name: "Edit LM Studio" });
	await expect(dialog.getByRole("group", { name: "API key" })).toContainText(
		"Re-enter key",
	);
	await dialog.getByRole("button", { name: "Remove" }).click();
	await dialog.getByRole("button", { name: "Save" }).click();
	await expect(dialog).toBeHidden();
	await expect(card).toContainText("No key");
	await expect(card.getByRole("status")).toContainText("12 models");
	expect(sent.map(({ method, path }) => `${method} ${path}`)).toEqual([
		"PATCH /api/providers/2",
		"DELETE /api/providers/2/key",
		"POST /api/providers/2/test",
	]);
});
