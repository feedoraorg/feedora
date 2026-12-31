// SPDX-License-Identifier: AGPL-3.0-only

// Builds the UI kit test page (ui-kit.html) next to the app's build, so the
// backend serves it with the app's headers. Only the e2e tests build it; it
// is never part of the image.
import { fileURLToPath } from "node:url";
import { mergeConfig } from "vite";
import app from "../../vite.config";

export default mergeConfig(app, {
	root: fileURLToPath(new URL(".", import.meta.url)),
	build: {
		// The app's build, in the same folder, already wrote its own.
		license: false,
		manifest: false,
		rolldownOptions: { input: "ui-kit.html" },
	},
});
