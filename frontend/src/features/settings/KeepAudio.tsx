import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useLocale } from "react-aria-components";
import { api } from "../../lib/api";
import { plural, t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import { Select } from "../../ui/Select";
import { FormError, messageOf } from "./AccountSection";
import { Row } from "./Rows";
import styles from "./Settings.module.css";
import { isShorter, KEEP_AUDIO_DAYS, type KeepAudioDays } from "./sections";

/** Keep audio files (architecture §12). A shorter period deletes the older
    MP3s at once, so it asks first with how many; a longer one, or Forever,
    saves at once. */
export function KeepAudioRow({
	value,
	onChange,
}: {
	value: KeepAudioDays;
	onChange: (days: KeepAudioDays) => void;
}) {
	const [asked, setAsked] = useState<KeepAudioDays | null>(null);
	const countId = useId();
	return (
		<Row label={t("keepAudio.label")} help={t("keepAudio.help")}>
			{(labels) => (
				<>
					<Select
						{...labels}
						options={KEEP_AUDIO_DAYS.map((days) => ({
							id: String(days),
							label: t(`keepAudio.${days}`),
						}))}
						value={String(value)}
						onChange={(id) => {
							// Ids come from KEEP_AUDIO_DAYS.
							const days = Number(id) as KeepAudioDays;
							if (isShorter(value, days)) setAsked(days);
							else onChange(days);
						}}
					/>
					<Dialog
						title={t("keepAudio.confirmTitle")}
						role="alertdialog"
						aria-describedby={countId}
						isOpen={asked !== null}
						onOpenChange={(isOpen) => !isOpen && setAsked(null)}
					>
						{(close) =>
							asked !== null && (
								<Confirm
									countId={countId}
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
	countId,
	days,
	onCancel,
	onConfirm,
}: {
	countId: string;
	days: KeepAudioDays;
	onCancel: () => void;
	onConfirm: () => void;
}) {
	const { locale } = useLocale();
	const removal = useQuery({
		queryKey: ["audio-removal", days],
		queryFn: ({ signal }) =>
			api("get", "/api/settings/audio-removal", { query: { days }, signal }),
		gcTime: 0,
	});
	const files = removal.data?.files;
	const error = removal.isError ? messageOf(removal.error, locale) : null;
	return (
		<div className={styles.form}>
			{/* Live, so the count is read out when it arrives after the dialog's
			    name and its first focus. */}
			<p id={countId} aria-live="polite">
				{files !== undefined &&
					(files === 0
						? t("keepAudio.none")
						: plural("keepAudio.text", files, {
								count: new Intl.NumberFormat(locale).format(files),
							}))}
			</p>
			{error && <FormError>{error}</FormError>}
			<DialogActions>
				<Button onPress={onCancel}>{t("dialog.cancel")}</Button>
				<Button
					variant="danger"
					isDisabled={files === undefined}
					onPress={onConfirm}
				>
					{t("keepAudio.confirm", { period: t(`keepAudio.${days}`) })}
				</Button>
			</DialogActions>
		</div>
	);
}
