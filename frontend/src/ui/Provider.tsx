import type { ReactNode } from "react";
import { I18nProvider } from "react-aria-components";

/** Gives the React Aria components the interface's language, for their own
    built-in labels (such as a dialog's hidden dismiss button), instead of the
    browser's. */
export function UiProvider({ children }: { children: ReactNode }) {
	return (
		<I18nProvider locale={document.documentElement.lang}>
			{children}
		</I18nProvider>
	);
}
