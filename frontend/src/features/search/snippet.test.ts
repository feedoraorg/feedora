// SPDX-License-Identifier: AGPL-3.0-only

import { isValidElement } from "react";
import { expect, test } from "vitest";
import { snippetNodes } from "./snippet";

test("matches are marked and the text around them stays text", () => {
	const nodes = snippetNodes([
		{ text: "…", match: false },
		{ text: "the ", match: false },
		{ text: "Élysée", match: true },
		{ text: " said ", match: false },
		{ text: "élysée", match: true },
		{ text: "…", match: false },
	]);
	expect(nodes).toHaveLength(6);
	expect(nodes.slice(0, 2)).toEqual(["…", "the "]);
	const [first, , second] = nodes.slice(2);
	for (const node of [first, second]) {
		expect(isValidElement(node) && node.type).toBe("mark");
	}
	expect(isValidElement(first) && first.props).toEqual({ children: "Élysée" });
	// Each mark has its own key.
	expect(isValidElement(first) && first.key).not.toBe(
		isValidElement(second) && second.key,
	);
});

test("markup in the text is shown as text", () => {
	const nodes = snippetNodes([
		{ text: "<b>", match: true },
		{ text: "<script>alert(1)</script>", match: false },
	]);
	expect(isValidElement(nodes[0]) && nodes[0].props).toEqual({
		children: "<b>",
	});
	expect(nodes[1]).toBe("<script>alert(1)</script>");
});

test("a title-only article has no snippet", () => {
	expect(snippetNodes([])).toEqual([]);
});
