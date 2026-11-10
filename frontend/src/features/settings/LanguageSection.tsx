import { useLocale } from "react-aria-components";
import type { Settings } from "../../lib/apiTypes";
import { interfaceLanguage, t } from "../../lib/i18n";
import { formatDate } from "../../lib/time";
import { Select } from "../../ui/Select";
import { Group, Row } from "./Rows";
import {
	automatic,
	hourCycleOptions,
	languageOptions,
	regionOptions,
} from "./regions";
import styles from "./Settings.module.css";

// A number with thousands and decimals, for the preview.
const SAMPLE_NUMBER = 1234.5;

/** Language and region: the interface language, the regional and time
    format, each Automatic unless chosen, the app's time zone and a preview of
    the result. */
export function LanguageSection({
	settings,
	timeZone,
	onChange,
}: {
	settings: Settings;
	timeZone: string | undefined;
	onChange: (change: Partial<Settings>) => void;
}) {
	const language = document.documentElement.lang;
	// The locale in use, with this change shown at once (lib/locale.ts).
	const { locale } = useLocale();
	const auto = automatic(language, settings, navigator.language);
	return (
		<Group>
			<Row
				label={t("settings.interfaceLanguage")}
				help={t("settings.interfaceLanguageHelp")}
			>
				{(labels) => (
					<Select
						{...labels}
						options={languageOptions(
							interfaceLanguage("auto", navigator.languages),
						)}
						value={settings.interface_language}
						onChange={(interface_language) => onChange({ interface_language })}
					/>
				)}
			</Row>
			<Row
				label={t("settings.regionalFormat")}
				help={t("settings.regionalFormatHelp")}
			>
				{(labels) => (
					<Select
						{...labels}
						options={regionOptions(language, auto.region, settings.region)}
						value={settings.region}
						onChange={(region) => onChange({ region })}
					/>
				)}
			</Row>
			<Row label={t("settings.timeFormat")}>
				{(labels) => (
					<Select
						{...labels}
						options={hourCycleOptions(auto.hourCycle)}
						value={settings.hour_cycle}
						onChange={(hour_cycle) => onChange({ hour_cycle })}
					/>
				)}
			</Row>
			{timeZone && (
				<>
					<Row label={t("settings.timeZone")} help={t("settings.timeZoneHelp")}>
						{() => <span className={styles.value}>{timeZone}</span>}
					</Row>
					<Row label={t("settings.preview")}>
						{() => (
							<span className={styles.value} data-testid="locale-preview">
								{formatDate(new Date().toISOString(), timeZone, locale)} ·{" "}
								{SAMPLE_NUMBER.toLocaleString(locale)}
							</span>
						)}
					</Row>
				</>
			)}
		</Group>
	);
}
