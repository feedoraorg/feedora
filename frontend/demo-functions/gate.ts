// SPDX-License-Identifier: AGPL-3.0-only

// The demo's sign-in (architecture §4, Demo), on Cloudflare Pages: it answers
// the app's own sign-in page, and refuses the demo's content without the
// cookie that sets. It keeps crawlers out; it is no protection, the user name
// and password being public (the page comes with them filled in).
const USERNAME = "demo";
const PASSWORD = "demo";
const COOKIE = "feedora_demo=1";
const ATTRIBUTES = "Path=/; HttpOnly; Secure; SameSite=Lax";
const THIRTY_DAYS = 30 * 24 * 60 * 60;

/** What a Pages Function gets of its request, as far as this one needs. */
export type Context = { request: Request; next: () => Promise<Response> };

function problem(code: string): Response {
	return Response.json(
		{ code, detail: code },
		{ status: 401, headers: { "Content-Type": "application/problem+json" } },
	);
}

function setCookie(maxAge: number): Response {
	return new Response(null, {
		status: 204,
		headers: { "Set-Cookie": `${COOKIE}; Max-Age=${maxAge}; ${ATTRIBUTES}` },
	});
}

export async function gate({ request, next }: Context): Promise<Response> {
	const { pathname } = new URL(request.url);
	if (request.method === "POST" && pathname === "/api/auth/login") {
		const given = await request.json().catch(() => null);
		const { username, password } = (given ?? {}) as Record<string, unknown>;
		return username === USERNAME && password === PASSWORD
			? setCookie(THIRTY_DAYS)
			: problem("login_failed");
	}
	if (
		request.method === "POST" &&
		(pathname === "/api/auth/logout" || pathname === "/api/auth/logout-all")
	) {
		return setCookie(0);
	}
	const cookies = (request.headers.get("Cookie") ?? "").split("; ");
	return cookies.includes(COOKIE) ? next() : problem("not_signed_in");
}
