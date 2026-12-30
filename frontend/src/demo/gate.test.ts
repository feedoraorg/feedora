// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { gate } from "../../demo-functions/gate";

const ask = (path: string, init?: RequestInit) =>
	gate({
		request: new Request(`https://demo.example.com${path}`, init),
		next: async () => new Response("content"),
	});
const signIn = (username: string, password: string) =>
	ask("/api/auth/login", {
		method: "POST",
		body: JSON.stringify({ username, password }),
	});

test("the demo's content needs its sign-in", async () => {
	const refused = await ask("/demo/answers.json");
	expect(refused.status).toBe(401);
	expect(await refused.json()).toMatchObject({ code: "not_signed_in" });

	const signedIn = await signIn("demo", "demo");
	expect(signedIn.status).toBe(204);
	const cookie = signedIn.headers.get("Set-Cookie") ?? "";
	expect(cookie).toContain("HttpOnly; Secure");
	const answer = await ask("/demo/answers.json", {
		headers: { Cookie: `other=2; ${cookie.split(";")[0]}` },
	});
	expect(await answer.text()).toBe("content");
});

test("a wrong password gets the app's own refusal", async () => {
	const refused = await signIn("demo", "wrong");
	expect(refused.status).toBe(401);
	expect(await refused.json()).toMatchObject({ code: "login_failed" });
	expect(refused.headers.get("Set-Cookie")).toBeNull();
	const empty = await ask("/api/auth/login", { method: "POST", body: "" });
	expect(empty.status).toBe(401);
});

test("signing out, here or everywhere, ends the visit", async () => {
	for (const path of ["/api/auth/logout", "/api/auth/logout-all"]) {
		const answer = await ask(path, { method: "POST" });
		expect(answer.headers.get("Set-Cookie")).toContain("Max-Age=0");
	}
});
