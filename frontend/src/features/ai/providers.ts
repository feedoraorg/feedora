import type { Provider } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";

/** "Key ••••abcd", "No key", or "Re-enter key" when the stored one was
    encrypted with a secret since replaced. */
export function keyLabel({
	key_last4,
	needs_key,
}: Pick<Provider, "key_last4" | "needs_key">): string {
	if (needs_key) return t("providers.reenterKey");
	if (key_last4 === null) return t("providers.noKey");
	return t("providers.key", { last4: `••••${key_last4}` });
}

/** Why a provider can't be deleted, naming the model settings that use it in
    the interface language. */
export function inUseMessage(
	usedBy: Provider["used_by"],
	language: string,
): string {
	const names = usedBy.map((kind) => t(`providers.setting.${kind}`));
	const settings = new Intl.ListFormat(language, { type: "conjunction" });
	return plural("providers.inUse", names.length, {
		settings: settings.format(names),
	});
}
