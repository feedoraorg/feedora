// SPDX-License-Identifier: AGPL-3.0-only

/** Whether this is the demo build (`npm run build:demo`), whose answers are
    recorded: it can't change what a server would keep. */
export const IS_DEMO = import.meta.env.MODE === "demo";
