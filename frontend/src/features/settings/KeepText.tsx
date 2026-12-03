import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useLocale } from "react-aria-components";
import { api } from "../../lib/api";
import { type PluralKey, plural, t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import { Select } from "../../ui/Select";
import { FormError, messageOf } from "./AccountSection";
import { Row } from "./Rows";
import styles from "./Settings.module.css";
import { isShorter, KEEP_TEXT_DAYS, type KeepTextDays } from "./sections";

/** Keep article text. A shorter period removes text tonight, so it asks first
    with what it would remove; a longer one, or Forever, saves at once. */
export function KeepTextRow({
	value,
	onChange,
}: {
	value: KeepTextDays;
	onChange: (days: KeepTextDays) => void;
}) {
	const [asked, setAsked] = useState<KeepTextDays | null>(null);
	return (
		<Row label={t("keepText.label")} help={t("keepText.help")}>
			{(labels) => (
				<>
					<Select
						{...labels}
						options={KEEP_TEXT_DAYS.map((days) => ({
							id: String(days),
							label: t(`keepText.${days}`),
						}))}
						value={String(value)}
						onChange={(id) => {
							// Ids come from KEEP_TEXT_DAYS.
							const days = Number(id) as KeepTextDays;
							if (isShorter(value, days)) setAsked(days);
							else onChange(days);
						}}
					/>
					<Dialog
						title={t("keepText.confirmTitle")}
						role="alertdialog"
						isOpen={asked !== null}
						onOpenChange={(isOpen) => !isOpen && setAsked(null)}
					>
						{(close) =>
							asked !== null && (
								<Confirm
									days={asked}
									onCancel={close}
									onConfirm={() => {
										onChange(asked);
										close();
									}}
								/>
							)
						}
					</Dialog>
				</>
			)}
		</Row>
	);
}

function Confirm({
	days,
	onCancel,
	onConfirm,
}: {
	days: KeepTextDays;
	onCancel: () => void;
	onConfirm: () => void;
}) {
	const { locale } = useLocale();
	const removal = useQuery({
		queryKey: ["text-removal", days],
		queryFn: ({ signal }) =>
			api("get", "/api/settings/text-removal", {
				query: { days },
				signal,
			}),
		gcTime: 0,
	});
	const data = removal.data;
	const numbers = new Intl.NumberFormat(locale);
	const counted = (key: PluralKey, count: number) =>
		plural(key, count, { count: numbers.format(count) });
	const error = removal.isError ? messageOf(removal.error, locale) : null;
	return (
		<div className={styles.form}>
			{data && (
				<p>
					{t("keepText.text", {
						articles: counted("keepText.articles", data.articles),
						summaries: counted("keepText.summaries", data.summaries),
						translations: counted("keepText.translations", data.translations),
						chats: counted("keepText.chats", data.chats),
					})}
				</p>
			)}
			{error && <FormError>{error}</FormError>}
			<DialogActions>
				<Button onPress={onCancel}>{t("dialog.cancel")}</Button>
				<Button variant="danger" isDisabled={!data} onPress={onConfirm}>
					{t("keepText.confirm", {
						period: t(`keepText.${days}`),
					})}
				</Button>
			</DialogActions>
		</div>
	);
}
