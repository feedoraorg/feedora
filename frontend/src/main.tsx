// SPDX-License-Identifier: AGPL-3.0-only

import { QueryClientProvider } from "@tanstack/react-query";
import { StrictMode, startTransition } from "react";
import { createRoot } from "react-dom/client";
import { queryClient } from "./app/queryClient";
import { openUrl } from "./app/router";
import { Shell } from "./app/Shell";
import "./styles/tokens.css";
import "./styles/fonts.css";
import "./styles/global.css";
import { loadRememberedCjkFonts } from "./lib/cjkFonts";
import { loadLanguage } from "./lib/language";
import { UiProvider } from "./ui/Provider";
import { Toasts } from "./ui/Toast";
import { keepTabInView } from "./ui/tabInView";

const root = document.getElementById("root");
if (!root) throw new Error("#root is missing from index.html");

// Before the first render, so that cached CJK fonts apply to its paint.
loadRememberedCjkFonts();
keepTabInView();

const app = createRoot(root);
// In the interface language, once its catalog has loaded.
void loadLanguage().then(() =>
	startTransition(() =>
		app.render(
			<StrictMode>
				<QueryClientProvider client={queryClient}>
					<UiProvider navigate={openUrl}>
						<Shell />
						<Toasts />
					</UiProvider>
				</QueryClientProvider>
			</StrictMode>,
		),
	),
);
