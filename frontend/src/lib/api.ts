// SPDX-License-Identifier: AGPL-3.0-only

import { apiUrl, quickSignal, takeEarly } from "../app/boot";
import { libraryFacts } from "../features/offline/device";
import {
	foundFeedora,
	isFeedoraAway,
	lostFeedora,
	serverOrKept,
} from "../features/offline/reach";
import type { paths } from "./apiTypes";
import { hasMessage, sentences, t } from "./i18n";

type Method = "get" | "put" | "post" | "delete" | "patch";
type Operation<P extends keyof paths, M> = paths[P][M & keyof paths[P]];
type Result<P extends keyof paths, M> = (Operation<P, M> & {
	response: unknown;
})["response"];
type QueryOf<P extends keyof paths, M> =
	Operation<P, M> extends {
		query: infer Q extends object;
	}
		? Q
		: never;
type PathOf<P extends keyof paths, M> =
	Operation<P, M> extends { path: infer T extends object } ? T : never;
type BodyOf<P extends keyof paths, M> =
	Operation<P, M> extends { body: infer B } ? B : never;
type Options<P extends keyof paths, M> = {
	signal?: AbortSignal;
	/** Gives up after 30 s (`quickSignal`), as a lost connection. */
	isQuick?: boolean;
	/** Never what this device keeps to read offline (features/offline). */
	isFresh?: boolean;
	query?: QueryOf<P, M>;
	body?: BodyOf<P, M>;
} & ([PathOf<P, M>] extends [never]
	? { path?: never }
	: { path: PathOf<P, M> });
/** Left out only for a route without parameters in its path. */
type Args<P extends keyof paths, M> = [PathOf<P, M>] extends [never]
	? [options?: Options<P, M>]
	: [options: Options<P, M>];

/** A failed request; `message` is the UI string for `code`, else the server's
 * English `detail`, then another service's own words about it, if any.
 * `network_error` means Feedora can't be reached.
 * `retryAfter`: the seconds to wait before trying again, when the server says. */
export class ApiError extends Error {
	constructor(
		readonly status: number,
		readonly code: string,
		message: string,
		readonly retryAfter: number | null = null,
		/** Another service's own words about it (`said`), untranslated. */
		readonly said: string | null = null,
	) {
		super(message);
	}
}

// Refusals that say more than which change failed.
const SAID = new Set(["demo_read_only", "disk_full"]);

/** The toast for a change that failed: its reason when the demo refused it or
    the disk is full, else `fallback`. */
export function failedChange(error: unknown, fallback: string): string {
	return error instanceof ApiError && SAID.has(error.code)
		? error.message
		: fallback;
}

const GATEWAY_ERRORS = new Set([502, 503, 504]);
const isProblemOf = (response: Response) =>
	response.headers.get("Content-Type") === "application/problem+json";
/** Whether a reverse proxy answers for Feedora, down or restarting. */
const isDown = (response: Response) =>
	GATEWAY_ERRORS.has(response.status) && !isProblemOf(response);

export async function api<
	P extends keyof paths,
	M extends Method & keyof paths[P],
>(method: M, route: P, ...[options]: Args<P, M>): Promise<Result<P, M>> {
	const {
		signal,
		isQuick,
		isFresh,
		query,
		path,
		body,
	}: Partial<Options<P, M>> = options ?? {};
	const params = (path ?? {}) as Record<string, unknown>;
	const url = apiUrl(
		route.replace(/\{(\w+)\}/g, (_, name: string) => {
			if (params[name] === undefined) throw new Error(`${route}: no ${name}`);
			return encodeURIComponent(String(params[name]));
		}),
		query,
	);
	const init: RequestInit = {
		method: method.toUpperCase(),
		signal: isQuick
			? quickSignal(signal, isFeedoraAway() ? 10_000 : undefined)
			: signal,
	};
	if (body !== undefined) {
		init.headers = { "Content-Type": "application/json" };
		init.body = JSON.stringify(body);
	}
	const ask = () => send<Result<P, M>>(url, init, signal);
	return method === "get" && !isFresh && libraryFacts()
		? serverOrKept(url, ask, () => lostError("offline.notKept"))
		: ask();
}

const lostError = (
	message: "error.network_error" | "offline.notKept" = "error.network_error",
) => new ApiError(0, "network_error", t(message));

/** Sends a request; its JSON answer. */
async function send<T>(
	url: string,
	init: RequestInit,
	signal: AbortSignal | undefined,
): Promise<T> {
	// A request app/boot.ts started for the first screen, if it is this one.
	const early = init.method === "GET" ? takeEarly(url) : undefined;
	const lost = (error: unknown) => {
		if (signal?.aborted) throw error;
		lostFeedora();
		throw lostError();
	};
	const response = await (early ?? fetch(url, init)).catch(lost);
	if (isDown(response)) lostFeedora();
	else foundFeedora();
	if (response.ok) {
		// The generated types give a route without content a `null` response.
		if (response.status === 204) return null as never;
		return response.json().catch((error) => {
			// Cut short on its way, unless it came whole and isn't JSON.
			if (!(error instanceof SyntaxError)) return lost(error);
			throw new ApiError(response.status, "unknown", t("error.unknown"));
		});
	}
	throw await failure(response);
}

/** The error a response that isn't ok stands for. */
export async function failure(response: Response): Promise<ApiError> {
	const isProblem = isProblemOf(response);
	if (isDown(response)) {
		return new ApiError(
			response.status,
			"network_error",
			t("error.network_error"),
		);
	}
	const problem =
		(isProblem && (await response.json().catch(() => null))) || {};
	// A body over the limit, Feedora's or a reverse proxy's, is refused in
	// plain text.
	const fallback = response.status === 413 ? "content_too_large" : "unknown";
	const code = typeof problem.code === "string" ? problem.code : fallback;
	// Seconds only: Feedora never sends an HTTP date.
	const wait = response.headers.get("Retry-After") ?? "";
	const retryAfter = /^\d{1,9}$/.test(wait) ? Number(wait) : null;
	return new ApiError(
		response.status,
		code,
		problemMessage(code, problem.detail, problem.said, problem.site),
		retryAfter,
		typeof problem.said === "string" && problem.said ? problem.said : null,
	);
}

/** The UI string for a problem's `code`, else its English `detail`, followed
    by `said`, another service's own words, such as an AI provider's reason
    for a refusal, quoted as they are (architecture §16), or by what can be
    added from `site`, the supported site whose address was refused. */
export function problemMessage(
	code: string,
	detail: unknown,
	said: unknown,
	site?: unknown,
): string {
	const key = `error.${code}`;
	const message = hasMessage(key)
		? t(key)
		: typeof detail === "string"
			? detail
			: t("error.unknown");
	const add = `site.${site}.add`;
	if (hasMessage(add)) return sentences(message, t(add));
	return typeof said === "string" && said
		? sentences(message, t("error.said", { said }))
		: message;
}

/** A query's retry rule when only a server error may pass on a new try:
    an article that doesn't exist won't appear by asking again. */
export function retryServerErrors(failures: number, error: Error): boolean {
	return error instanceof ApiError && error.status >= 500 && failures < 3;
}
