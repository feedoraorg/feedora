// SPDX-License-Identifier: AGPL-3.0-only

import type { QueryClient } from "@tanstack/react-query";
import type { Status } from "../../lib/apiTypes";
import { isFeedoraAway, keptAnswer } from "../offline/reach";
import { STATUS_KEY } from "./status";

/** While Feedora can't be reached, shows the status this device keeps, with
    the counts of the articles as they were left here. */
export async function showKeptStatus(queryClient: QueryClient) {
	if (!isFeedoraAway()) return;
	const kept = await keptAnswer("/api/status");
	if (kept && isFeedoraAway())
		queryClient.setQueryData(STATUS_KEY, kept as Status);
}
