// SPDX-License-Identifier: AGPL-3.0-only

import { useLocale } from "react-aria-components";
import type { Settings } from "../../lib/apiTypes";
import { interfaceLanguage, t } from "../../lib/i18n";
import { formatDate } from "../../lib/time";
import { WorksInDemo } from "../../ui/InDemo";
import { Select } from "../../ui/Select";
import { OutputLanguageRow } from "../ai/OutputLanguageRow";
import { Group, Row } from "./Rows";
import {
	automatic,
	hourCycleOptions,
	languageOptions,
	regionOptions,
	timeZoneOptions,
} from "./regions";
import styles from "./Settings.module.css";

// A number with thousands and decimals, for the preview.
const SAMPLE_NUMBER = 1234.5;

/** Language and region: the interface language, the AI output language that
    follows it by default, the regional and time
    format, each Automatic unless chosen, the app's time zone (fixed while
    the container's TZ sets it) and a preview of the result. */
export function LanguageSection({
	settings,
	timeZone,
	timeZoneFromEnv,
	onChange,
}: {
	settings: Settings;
	timeZone: string | undefined;
	timeZoneFromEnv: boolean;
	onChange: (change: Partial<Settings>) => void;
}) {
	const language = document.documentElement.lang;
	// The locale in use, with this change shown at once (lib/locale.ts).
	const { locale } = useLocale();
	const auto = automatic(language, settings, navigator.language);
	// The setting, shown at once when changed, unless TZ fixes the zone.
	// Nothing until the status says which.
	const zone =
		timeZone && !timeZoneFromEnv ? (settings.time_zone ?? timeZone) : timeZone;
	return (
		<Group title={t("settings.language")} anchor="language">
			<WorksInDemo>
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
							onChange={(interface_language) =>
								onChange({ interface_language })
							}
						/>
					)}
				</Row>
			</WorksInDemo>
			<OutputLanguageRow
				value={settings.ai_output_language}
				interfaceSetting={settings.interface_language}
				automaticLanguage={settings.automatic_language}
				onChange={(ai_output_language) => onChange({ ai_output_language })}
			/>
			<WorksInDemo>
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
			</WorksInDemo>
			{zone && (
				<>
					<Row
						label={t("settings.timeZone")}
						help={t(
							timeZoneFromEnv
								? "settings.timeZoneFromEnv"
								: "settings.timeZoneHelp",
						)}
					>
						{(labels) => (
							<Select
								{...labels}
								options={timeZoneOptions(zone)}
								value={zone}
								// Not false, which would undo the demo's (InDemo.tsx).
								isDisabled={timeZoneFromEnv || undefined}
								onChange={(time_zone) => onChange({ time_zone })}
							/>
						)}
					</Row>
					<Row label={t("settings.preview")}>
						{() => (
							<span className={styles.value} data-testid="locale-preview">
								{formatDate(new Date().toISOString(), zone, locale)} ·{" "}
								{SAMPLE_NUMBER.toLocaleString(locale)}
							</span>
						)}
					</Row>
				</>
			)}
		</Group>
	);
}
