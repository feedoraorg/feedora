import type { ReactNode } from "react";
import { I18nProvider, RouterProvider } from "react-aria-components";
import { formatLocale } from "../lib/i18n";

export type UiProviderProps = {
	/** Opens an app URL without reloading, for links. Without it links load
	    the page. */
	navigate?: (href: string) => void;
	children: ReactNode;
};

// The interface language with the browser's region, read once.
const locale = formatLocale(document.documentElement.lang, navigator.language);

/** Gives the React Aria components, and every date and number formatter
    through `useLocale()`, the interface's language with the browser's region
    (lib/i18n.ts formatLocale): built-in labels (such as a dialog's hidden
    dismiss button) in the interface language, dates and numbers in the
    browser's regional format. Also gives the app's router for links. */
export function UiProvider({ navigate, children }: UiProviderProps) {
	const ui = <I18nProvider locale={locale}>{children}</I18nProvider>;
	return navigate ? (
		<RouterProvider navigate={navigate}>{ui}</RouterProvider>
	) : (
		ui
	);
}
