import { QueryClientProvider } from "@tanstack/react-query";
import { StrictMode, startTransition } from "react";
import { createRoot } from "react-dom/client";
import { queryClient } from "./app/queryClient";
import { openUrl, parseRoute } from "./app/router";
import { Shell } from "./app/Shell";
import "./styles/tokens.css";
import "./styles/fonts.css";
import "./styles/global.css";
import { PHONE, pageOf } from "./features/vitals/page";
import { loadRememberedCjkFonts } from "./lib/cjkFonts";
import { whenIdle } from "./lib/idle";
import { UiProvider } from "./ui/Provider";
import { Toasts } from "./ui/Toast";

const root = document.getElementById("root");
if (!root) throw new Error("#root is missing from index.html");

// Before the first render, so that cached CJK fonts apply to its paint.
loadRememberedCjkFonts();

const app = createRoot(root);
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
);

// Field Core Web Vitals, of the page the app loaded on. The measuring code
// loads once the first screen is idle, as web-vitals advises.
const page = pageOf(parseRoute(location.href));
if (page) {
	const device = matchMedia(PHONE).matches ? "phone" : "desktop";
	whenIdle(
		() =>
			void import("./features/vitals/report")
				.then(({ reportVitals }) => reportVitals({ page, device }))
				.catch(() => {}),
	);
}
