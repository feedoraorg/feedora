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
