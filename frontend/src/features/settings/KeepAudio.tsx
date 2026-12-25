import { useQuery } from "@tanstack/react-query";
import { useId } from "react";
import { useLocale } from "react-aria-components";
import { api } from "../../lib/api";
import { plural, t } from "../../lib/i18n";
import { ConfirmForm } from "./ConfirmForm";
import { KeepDaysRow, type ShorterPeriod } from "./KeepDaysRow";
import { KEEP_AUDIO_DAYS, type KeepAudioDays } from "./sections";

/** Keep audio files (architecture §12). A shorter period deletes the older
    MP3s at once, so it asks first with how many. */
export function KeepAudioRow({
	value,
	onChange,
}: {
	value: KeepAudioDays;
	onChange: (days: KeepAudioDays) => void;
}) {
	const countId = useId();
	return (
		<KeepDaysRow
			label={t("keepAudio.label")}
			help={t("keepAudio.help")}
			periods={KEEP_AUDIO_DAYS}
			nameOf={(days) => t(`keepAudio.${days}`)}
			value={value}
			onChange={onChange}
			question={t("keepAudio.confirmTitle")}
			questionId={countId}
		>
			{(asked) => <Confirm countId={countId} {...asked} />}
		</KeepDaysRow>
	);
}

function Confirm({
	countId,
	days,
	...actions
}: ShorterPeriod<KeepAudioDays> & { countId: string }) {
	const { locale } = useLocale();
	const removal = useQuery({
		queryKey: ["audio-removal", days],
		queryFn: ({ signal }) =>
			api("get", "/api/settings/audio-removal", { query: { days }, signal }),
		gcTime: 0,
	});
	const files = removal.data?.files;
	return (
		<ConfirmForm
			action={t("keepAudio.confirm", { period: t(`keepAudio.${days}`) })}
			error={removal.error}
			isDisabled={files === undefined}
			{...actions}
		>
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
		</ConfirmForm>
	);
}
