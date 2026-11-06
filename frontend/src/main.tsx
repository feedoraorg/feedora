import { QueryClientProvider } from "@tanstack/react-query";
import { StrictMode, startTransition } from "react";
import { createRoot } from "react-dom/client";
import { queryClient } from "./app/queryClient";
import { openUrl } from "./app/router";
import { Shell } from "./app/Shell";
import "./styles/tokens.css";
import "./styles/fonts.css";
import "./styles/global.css";
import { UiProvider } from "./ui/Provider";
import { Toasts } from "./ui/Toast";

const root = document.getElementById("root");
if (!root) throw new Error("#root is missing from index.html");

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
