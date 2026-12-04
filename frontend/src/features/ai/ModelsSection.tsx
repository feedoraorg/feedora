import { useState } from "react";
import { useLocale } from "react-aria-components";
import type { Settings } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { isComposingPress } from "../../lib/keys";
import { Select } from "../../ui/Select";
import { Switch } from "../../ui/Switch";
import { TextField } from "../../ui/TextField";
import { Group, Row } from "../settings/Rows";
import rows from "../settings/Settings.module.css";
import { SUMMARIES_PER_DAY, type SummariesPerDay } from "../settings/sections";
import { useModelShown } from "../summary/SummaryCard";
import { detailLabel, SUMMARY_DETAILS } from "../summary/summary";
import { ModelSettingGroup, useModelSettings } from "./ModelSettingGroup";
import {
	languageOf,
	OUTPUT_LANGUAGES,
	outputLanguageOptions,
} from "./outputLanguage";
import { useProviders } from "./ProvidersSection";
import { UsageGroup } from "./UsageGroup";

/** The model settings, what the AI writes with them (its language, how much
    and when), then the usage table. */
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
	const { locale } = useLocale();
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
				<OutputLanguageRow
					value={settings.ai_output_language}
					interfaceSetting={settings.interface_language}
					onChange={(ai_output_language) => onChange({ ai_output_language })}
				/>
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

type Value = Settings["ai_output_language"];

/** The select's choice for a stored value: a language not among the 20 is
    Other, with its code in the field. */
function choiceOf(value: Value): string {
	if (value === "interface") return value;
	return (OUTPUT_LANGUAGES as readonly string[]).includes(value.tag)
		? value.tag
		: "other";
}

/** The code in the field for a stored value: a language outside the 20. */
function storedCode(value: Value): string {
	return value !== "interface" && choiceOf(value) === "other" ? value.tag : "";
}

function OutputLanguageRow({
	value,
	interfaceSetting,
	onChange,
}: {
	value: Value;
	interfaceSetting: string;
	onChange: (value: Value) => void;
}) {
	const language = document.documentElement.lang;
	// The select and the field show the stored value, which a failed save
	// rolls back, except while Other was just picked and no code saved yet.
	const stored = value === "interface" ? value : value.tag;
	const [shown, setShown] = useState(stored);
	const [isOtherPicked, setOtherPicked] = useState(false);
	const [code, setCode] = useState(() => storedCode(value));
	if (shown !== stored) {
		setShown(stored);
		setOtherPicked(false);
		setCode(storedCode(value));
	}
	const choice = isOtherPicked ? "other" : choiceOf(value);
	const typed = code.trim() ? languageOf(code, language) : null;
	// A code is saved once it names a language, when the field is left.
	const commit = () => {
		if (!typed) return;
		if (value !== "interface" && value.tag === typed.tag) return;
		onChange({ tag: typed.tag, name: typed.name });
	};
	return (
		<Row
			label={t("models.outputLanguage")}
			help={t("models.outputLanguageHelp")}
		>
			{(labels) => (
				<div className={rows.form}>
					<Select
						{...labels}
						options={outputLanguageOptions(language, interfaceSetting)}
						value={choice}
						onChange={(id) => {
							setOtherPicked(id === "other");
							if (id === "other") return;
							setCode(storedCode(value));
							if (id === "interface") return onChange("interface");
							const picked = languageOf(id, language);
							if (picked) onChange({ tag: picked.tag, name: picked.name });
						}}
					/>
					{choice === "other" && (
						<TextField
							label={t("models.languageCode")}
							description={typed?.label ?? t("models.languageCodeHelp")}
							// The name, as it is typed, is read out.
							isDescriptionLive
							value={code}
							onChange={setCode}
							onBlur={commit}
							onKeyDown={(event) => {
								if (
									event.key === "Enter" &&
									!isComposingPress(event.nativeEvent)
								) {
									commit();
								}
							}}
							autoComplete="off"
							spellCheck="false"
							isInvalid={code.trim() !== "" && typed === null}
							errorMessage={t("models.unknownCode")}
						/>
					)}
				</div>
			)}
		</Row>
	);
}
