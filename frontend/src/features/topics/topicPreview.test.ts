// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from "vitest";
import { nextMark } from "./TopicPreview";

test("a preview row's mark cycles neutral, belongs, doesn't belong", () => {
	expect(nextMark(undefined)).toBe(true);
	expect(nextMark(true)).toBe(false);
	expect(nextMark(false)).toBeUndefined();
});
