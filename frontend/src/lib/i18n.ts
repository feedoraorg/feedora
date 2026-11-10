import en from "../locales/en.json";

export type MessageKey = keyof typeof en;

const messages: Record<MessageKey, string> = en;

type Values = Record<string, string | number>;

/** Fills the `{name}` placeholders of a message; unknown ones stay visible. */
export function format(message: string, values: Values): string {
	return message.replace(/\{(\w+)\}/g, (placeholder, name: string) =>
		Object.hasOwn(values, name) ? String(values[name]) : placeholder,
	);
}

export function hasMessage(key: string): key is MessageKey {
	return Object.hasOwn(messages, key);
}

/** The UI string for `key`, with its placeholders filled from `values`. */
export function t(key: MessageKey, values: Values = {}): string {
	return format(messages[key], values);
}

/** The locale dates and numbers are written in: the interface `language`
    with the region and hour cycle of the browser's language, so an English
    interface in a French browser writes "10 Nov 2026, 10:36"
    (en-FR-u-hc-h23). Where `Intl` has no English data for the region (such
    as Brazil) dates keep the US order, but the hour cycle still follows the
    browser. A browser language without a region gives its likely one; an
    invalid one keeps `language`. */
export function formatLocale(language: string, browser: string): string {
	try {
		const { region } = new Intl.Locale(browser).maximize();
		const { hourCycle } = new Intl.DateTimeFormat(browser, {
			hour: "numeric",
		}).resolvedOptions();
		if (region) {
			return new Intl.Locale(language, { region, hourCycle }).toString();
		}
	} catch {
		// Not a language tag: the interface language alone.
	}
	return language;
}
