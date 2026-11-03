import { apiUrl, takeEarly } from "../app/boot";
import type { paths } from "./apiTypes";
import { hasMessage, t } from "./i18n";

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

/** A failed request; `message` is the UI string for `code`, else the server's
 * English `detail`. `network_error` means Feedora can't be reached. Path
 * parameters and request bodies join with their first route. */
export class ApiError extends Error {
	constructor(
		readonly status: number,
		readonly code: string,
		message: string,
	) {
		super(message);
	}
}

const GATEWAY_ERRORS = new Set([502, 503, 504]);

export async function api<
	P extends keyof paths,
	M extends Method & keyof paths[P],
>(
	method: M,
	route: P,
	{ signal, query }: { signal?: AbortSignal; query?: QueryOf<P, M> } = {},
): Promise<Result<P, M>> {
	const url = apiUrl(route, query);
	// A request app/boot.ts started for the first screen, if it is this one.
	const early = method === "get" ? takeEarly(url) : undefined;
	const response = await (
		early ?? fetch(url, { method: method.toUpperCase(), signal })
	).catch((error) => {
		throw signal?.aborted
			? error
			: new ApiError(0, "network_error", t("error.network_error"));
	});
	if (response.ok) {
		// The generated types give a route without content a `null` response.
		if (response.status === 204) return null as never;
		return response.json().catch(() => {
			throw new ApiError(response.status, "unknown", t("error.unknown"));
		});
	}
	const isProblem =
		response.headers.get("Content-Type") === "application/problem+json";
	// A reverse proxy answers so while Feedora is down or restarting.
	if (!isProblem && GATEWAY_ERRORS.has(response.status)) {
		throw new ApiError(
			response.status,
			"network_error",
			t("error.network_error"),
		);
	}
	const problem =
		(isProblem && (await response.json().catch(() => null))) || {};
	const code = typeof problem.code === "string" ? problem.code : "unknown";
	const detail =
		typeof problem.detail === "string" ? problem.detail : t("error.unknown");
	const key = `error.${code}`;
	throw new ApiError(response.status, code, hasMessage(key) ? t(key) : detail);
}
