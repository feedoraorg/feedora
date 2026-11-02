import { ApiError } from "../../lib/api";

export const STATUS_KEY = ["status"] as const;

/** The poll interval, also the longest wait between retries. */
export const STATUS_INTERVAL = 60_000;

/** The wait before retry `failures` (from 0) while Feedora can't be reached:
 * 2 s, doubling up to the poll interval. */
export function retryDelay(failures: number): number {
	return Math.min(2000 * 2 ** failures, STATUS_INTERVAL);
}

export function isNetworkError(error: unknown): boolean {
	return error instanceof ApiError && error.code === "network_error";
}

/** Whether the server runs another version than this bundle, which then
 * needs a reload. Unknown before the first status. */
export function isNewVersion(
	server: string | undefined,
	bundle: string,
): boolean {
	return server !== undefined && server !== bundle;
}
