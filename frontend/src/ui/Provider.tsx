import type { ReactNode } from "react";
import { I18nProvider, RouterProvider } from "react-aria-components";

export type UiProviderProps = {
	/** Opens an app URL without reloading, for links. Without it links load
	    the page. */
	navigate?: (href: string) => void;
	children: ReactNode;
};

/** Gives the React Aria components the interface's language, for their own
    built-in labels (such as a dialog's hidden dismiss button), instead of the
    browser's, and the app's router for links. */
export function UiProvider({ navigate, children }: UiProviderProps) {
	const ui = (
		<I18nProvider locale={document.documentElement.lang}>
			{children}
		</I18nProvider>
	);
	return navigate ? (
		<RouterProvider navigate={navigate}>{ui}</RouterProvider>
	) : (
		ui
	);
}
