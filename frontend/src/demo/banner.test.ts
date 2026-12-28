// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test, vi } from "vitest";
import { showBanner } from "./banner";

// Only what the banner uses of the DOM: the tests run without one.
type Fake = {
	children: Fake[];
	className: string;
	href: string;
	textContent: string;
	append: (...more: Fake[]) => void;
};

function element(): Fake {
	const node: Fake = {
		children: [],
		className: "",
		href: "",
		textContent: "",
		append(...more) {
			node.children.push(...more);
		},
	};
	return node;
}

test("the banner names the version and links to the install guide", () => {
	const shown = element();
	vi.stubGlobal("document", {
		createElement: element,
		body: { prepend: shown.append, classList: { add: () => {} } },
	});

	showBanner();

	const banner = shown.children[0];
	const text = banner?.children[0];
	const link = text?.children[0];
	expect(text?.textContent).toBe(
		`Demo of Feedora ${import.meta.env.FEEDORA_VERSION} with invented content. `,
	);
	expect(link?.textContent).toBe("Install Feedora.");
	expect(link?.href).toBe("https://feedora.org/docs/install/");
	vi.unstubAllGlobals();
});
