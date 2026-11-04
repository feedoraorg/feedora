import { tmpdir } from "node:os";
import { join } from "node:path";

// Not the backend's default (8080), so a running `feedora dev` doesn't clash.
export const PORT = 8081;

/** The data folder of the server the tests run against, emptied at its start;
    known to the tests that need a real session (lighthouse.spec.ts). */
export const DATA_DIR = join(tmpdir(), `feedora-e2e-${PORT}`);
