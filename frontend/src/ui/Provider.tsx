// SPDX-License-Identifier: AGPL-3.0-only

import { type ReactNode, useMemo } from "react";
import { I18nProvider, RouterProvider } from "react-aria-components";
import { formatLocale, setNumberLocale } from "../lib/i18n";
import { useLocaleChoice } from "../lib/locale";

declare module "react-aria-components" {
	interface RouterConfig {
		/** `as: "view"`: a view opened from the sidebar, in place of the one
		    shown (app/router.ts openView); `replace`: in place of the page
		    shown. */
		routerOptions: { as?: "view"; replace?: boolean };
	}
}

export type UiProviderProps = {
	/** Opens an app URL without reloading, for links, with the link's
	    `routerOptions`. Without it links load the page. */
	navigate?: (
		href: string,
		options?: { as?: "view"; replace?: boolean },
	) => void;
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
	const locale = useMemo(() => {
		const locale = formatLocale(
			document.documentElement.lang,
			choice,
			navigator.language,
		);
		// Before what is below renders: `t()` isn't a hook.
		setNumberLocale(locale);
		return locale;
	}, [choice]);
	const ui = <I18nProvider locale={locale}>{children}</I18nProvider>;
	return navigate ? (
		<RouterProvider navigate={navigate}>{ui}</RouterProvider>
	) : (
		ui
	);
}
