import { type ReactNode, useMemo } from "react";
import { I18nProvider, RouterProvider } from "react-aria-components";
import { formatLocale } from "../lib/i18n";
import { useLocaleChoice } from "../lib/locale";

export type UiProviderProps = {
	/** Opens an app URL without reloading, for links. Without it links load
	    the page. */
	navigate?: (href: string) => void;
	children: ReactNode;
};

/** Gives the React Aria components, and every date and number formatter
    through `useLocale()`, the interface's language with the chosen or the
    browser's region and time format (lib/i18n.ts formatLocale): built-in
    labels (such as a dialog's hidden dismiss button) in the interface
    language, dates and numbers in the regional format. A change of either
    format renders them again. Also gives the app's router for links. */
export function UiProvider({ navigate, children }: UiProviderProps) {
	const choice = useLocaleChoice();
	const locale = useMemo(
		() =>
			formatLocale(document.documentElement.lang, choice, navigator.language),
		[choice],
	);
	const ui = <I18nProvider locale={locale}>{children}</I18nProvider>;
	return navigate ? (
		<RouterProvider navigate={navigate}>{ui}</RouterProvider>
	) : (
		ui
	);
}
