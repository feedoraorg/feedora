// SPDX-License-Identifier: AGPL-3.0-only

/** For a part of the reader, which each article mounts again: it uses what the
 * shell holds and keeps fresh (after a change, on the way back to the tab or
 * online), without asking the server again. It still asks for what isn't
 * loaded. */
export const HELD = { refetchOnMount: false } as const;

export type QueryChoice = { refetchOnMount?: boolean };
