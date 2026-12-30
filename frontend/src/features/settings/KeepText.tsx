// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery } from "@tanstack/react-query";
import { useLocale } from "react-aria-components";
import { api } from "../../lib/api";
import { type PluralKey, plural, t } from "../../lib/i18n";
import { DialogQuestion } from "../../ui/Dialog";
import { ConfirmForm } from "./ConfirmForm";
import { KeepDaysRow, type ShorterPeriod } from "./KeepDaysRow";
import { KEEP_TEXT_DAYS, type KeepTextDays } from "./sections";

/** Keep article text. A shorter period removes text tonight, so it asks first
    with what it would remove. */
export function KeepTextRow({
	value,
	onChange,
}: {
	value: KeepTextDays;
	onChange: (days: KeepTextDays) => void;
}) {
	return (
		<KeepDaysRow
			label={t("keepText.label")}
			help={t("keepText.help")}
			periods={KEEP_TEXT_DAYS}
			nameOf={(days) => t(`keepText.${days}`)}
			value={value}
			onChange={onChange}
			question={t("keepText.confirmTitle")}
		>
			{(asked) => <Confirm {...asked} />}
		</KeepDaysRow>
	);
}

function Confirm({ days, ...actions }: ShorterPeriod<KeepTextDays>) {
	const { locale } = useLocale();
	const removal = useQuery({
		queryKey: ["text-removal", days],
		queryFn: ({ signal }) =>
			api("get", "/api/settings/text-removal", { query: { days }, signal }),
		gcTime: 0,
	});
	const data = removal.data;
	const numbers = new Intl.NumberFormat(locale);
	const counted = (key: PluralKey, count: number) =>
		plural(key, count, { count: numbers.format(count) });
	return (
		<ConfirmForm
			action={t("keepText.confirm", { period: t(`keepText.${days}`) })}
			error={removal.error}
			isDisabled={!data}
			{...actions}
		>
			<DialogQuestion isLive>
				{data?.articles === 0 && t("keepText.none")}
				{!!data?.articles &&
					t("keepText.text", {
						articles: counted("keepText.articles", data.articles),
						summaries: counted("keepText.summaries", data.summaries),
						translations: counted("keepText.translations", data.translations),
						chats: counted("keepText.chats", data.chats),
					})}
			</DialogQuestion>
		</ConfirmForm>
	);
}
