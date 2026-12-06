import { useLocale } from "react-aria-components";
import type { Settings } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Link } from "../../ui/Link";
import { Select } from "../../ui/Select";
import { Switch } from "../../ui/Switch";
import { Group, Row } from "../settings/Rows";
import { SUMMARIES_PER_DAY, type SummariesPerDay } from "../settings/sections";
import { useModelShown } from "../summary/SummaryCard";
import { detailLabel, SUMMARY_DETAILS } from "../summary/summary";
import {
	hasDeviceTranslator,
	useDeviceTranslation,
} from "../translation/translation";
import { ModelSettingGroup, useModelSettings } from "./ModelSettingGroup";
import { choiceOf } from "./OutputLanguageRow";
import { outputLanguageOptions } from "./outputLanguage";
import { useProviders } from "./ProvidersSection";
import { UsageGroup } from "./UsageGroup";

/** The model settings, what the AI writes with them (how much and when; its
    language is named, and set with the interface language), then the usage
    table. */
export function ModelsSection({
	settings,
	onChange,
	onSaved,
}: {
	settings: Settings;
	onChange: (change: Partial<Settings>) => void;
	onSaved: () => void;
}) {
	const { settings: stored, save } = useModelSettings(onSaved);
	const providers = useProviders().data;
	const [isModelShown, setModelShown] = useModelShown();
	const [isOnDevice, setOnDevice] = useDeviceTranslation();
	const { locale } = useLocale();
	const output = settings.ai_output_language;
	const writtenIn =
		outputLanguageOptions(
			document.documentElement.lang,
			settings.interface_language,
		).find((option) => option.id === choiceOf(output))?.label ??
		(output === "interface" ? undefined : output.name);
	return (
		<>
			{stored &&
				providers &&
				(["text", "chat", "speech", "discovery"] as const).map((kind) => (
					<ModelSettingGroup
						key={kind}
						kind={kind}
						// The address of the models is their first group.
						anchor={kind === "text" ? "models" : undefined}
						setting={stored[kind]}
						previewCharacters={stored.preview_characters}
						providers={providers}
						onSave={(change) => save(kind, change)}
					/>
				))}
			<Group title={t("models.writing")}>
				{/* Set with the interface language, which it follows by default. */}
				<Row label={t("models.outputLanguage")} help={writtenIn}>
					{() => (
						<Link href="/settings#language">{t("settings.language")}</Link>
					)}
				</Row>
				<Row
					label={t("models.summaryDetail")}
					help={t("models.summaryDetailHelp")}
				>
					{(labels) => (
						<Select
							{...labels}
							options={SUMMARY_DETAILS.map((id) => ({
								id,
								label: detailLabel(id),
							}))}
							value={settings.summary_detail}
							onChange={(summary_detail) => onChange({ summary_detail })}
						/>
					)}
				</Row>
				<Row
					label={t("models.autoSummaries")}
					help={t("models.autoSummariesHelp")}
				>
					{(labels) => (
						<Select
							{...labels}
							options={[
								{ id: "off", label: t("models.autoOff") },
								...SUMMARIES_PER_DAY.map((count) => ({
									id: String(count),
									label:
										count === 0
											? t("models.noLimit")
											: t("models.perDay", {
													count: count.toLocaleString(locale),
												}),
								})),
							]}
							value={
								settings.automatic_summaries
									? String(settings.automatic_summaries_per_day)
									: "off"
							}
							onChange={(id) =>
								onChange(
									id === "off"
										? { automatic_summaries: false }
										: {
												automatic_summaries: true,
												// Ids come from SUMMARIES_PER_DAY.
												automatic_summaries_per_day: Number(
													id,
												) as SummariesPerDay,
											},
								)
							}
						/>
					)}
				</Row>
				<Row label={t("models.autoTopics")} help={t("models.autoTopicsHelp")}>
					{(labels) => (
						<Switch
							{...labels}
							isSelected={settings.topic_suggestions_auto}
							onChange={(topic_suggestions_auto) =>
								onChange({ topic_suggestions_auto })
							}
						/>
					)}
				</Row>
				{hasDeviceTranslator() && (
					<Row label={t("models.onDevice")} help={t("models.onDeviceHelp")}>
						{(labels) => (
							<Switch
								{...labels}
								isSelected={isOnDevice}
								onChange={setOnDevice}
							/>
						)}
					</Row>
				)}
				<Row label={t("models.showModel")} help={t("models.showModelHelp")}>
					{(labels) => (
						<Switch
							{...labels}
							isSelected={isModelShown}
							onChange={setModelShown}
						/>
					)}
				</Row>
			</Group>
			<UsageGroup />
		</>
	);
}
