// SPDX-License-Identifier: AGPL-3.0-only

import { readFileSync } from "node:fs";
import type { Plugin } from "vite";

export const LICENSES_FILE = "licenses.txt";

const FONTS = "@fontsource-variable/";

function read(path: string): string {
	return readFileSync(new URL(`../${path}`, import.meta.url), "utf8").trim();
}

// The licenses Vite's own list leaves out: it follows the JavaScript modules
// of node_modules, so it sees neither the fonts, which come in through CSS,
// nor the icons, whose shapes are copied into src/ui/icons.
export function otherLicenses(): string {
	const { devDependencies } = JSON.parse(read("package.json"));
	const fonts = Object.keys(devDependencies)
		.filter((name) => name.startsWith(FONTS))
		.map((name) => `## ${name}\n\n${read(`node_modules/${name}/LICENSE`)}`);
	return [...fonts, `## Lucide icons\n\n${read("src/ui/icons/LICENSE")}`].join(
		"\n\n",
	);
}

// Completes the file Vite writes (`build.license`) with the ones above.
export function licenses(): Plugin {
	return {
		name: "feedora-licenses",
		enforce: "post",
		generateBundle: {
			order: "post",
			handler(_, bundle) {
				const file = bundle[LICENSES_FILE];
				if (file?.type !== "asset") return; // the UI kit page's build
				file.source = `${file.source}\n${otherLicenses()}\n`;
			},
		},
	};
}
