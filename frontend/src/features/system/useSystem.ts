// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { STATUS_INTERVAL } from "../status/status";

/** The System overview: each source's fetches, the background jobs, the
    recent problems and more, kept current while it shows. */
export function useSystem() {
	return useQuery({
		queryKey: ["system"],
		queryFn: ({ signal }) => api("get", "/api/system", { signal }),
		refetchInterval: STATUS_INTERVAL,
	});
}
