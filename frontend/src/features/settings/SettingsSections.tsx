import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { Settings } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { applyLanguage } from "../../lib/language";
import { Button, DownloadButton } from "../../ui/Button";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { Select } from "../../ui/Select";
import { Switch } from "../../ui/Switch";
import { showToast } from "../../ui/toasts";
import { ModelsSection } from "../ai/ModelsSection";
import { ProvidersSection } from "../ai/ProvidersSection";
import { FilterRules } from "../filters/FilterRules";
import { RecentlyHidden } from "../filters/RecentlyHidden";
import { SaveToFeedora } from "../pages/Bookmarklet";
import { ImportOpmlButton } from "../sources/OpmlImport";
import { SourceList } from "../sources/SourceList";
import { useSources } from "../sources/useSources";
import { isNetworkError, STATUS_KEY } from "../status/status";
import { useStatus } from "../status/useStatus";
import { AccountSection } from "./AccountSection";
import {
	DeleteOutputsRow,
	EraseSignalsRow,
	ResetFeedoraRow,
	ResetPreferencesRow,
} from "./DangerZoneSection";
import { DeviceAppearance } from "./DeviceAppearance";
import { DeviceVoices } from "./DeviceVoices";
import { KeepAudioRow } from "./KeepAudio";
import { KeepTextRow } from "./KeepText";
import { LanguageSection } from "./LanguageSection";
import { Group, Row } from "./Rows";
import styles from "./Settings.module.css";
import {
	FETCH_INTERVALS,
	type FetchInterval,
	intervalLabel,
	type Section,
} from "./sections";
import { SETTINGS_KEY, useSettings } from "./useSettings";

type Change = Partial<Settings>;

/** What the export holds, and how many sources it leaves out: a page read
    with rules is no feed another reader could take. */
function exportHelp(webPages: number): string {
	const help = t("opml.exportHelp");
	return webPages > 0 ? `${help} ${plural("opml.exportWeb", webPages)}` : help;
}

/** The settings of a section; `onSaved` runs as each change is saved. */
export function SectionContent({
	section,
	onSaved,
}: {
	section: Section;
	onSaved: () => void;
}) {
	const save = useSaveSettings(onSaved);
	const onChange = (change: Change) => save.mutate(change);
	const query = useSettings();
	const status = useStatus().data;
	const webPages =
		useSources().data?.filter((source) => source.kind === "web").length ?? 0;

	if (section === "account") return <AccountSection onSaved={onSaved} />;

	const settings = query.data;
	// Nothing shows while the settings load: they arrive at once.
	const failed = !settings && query.isError && (
		<div className={styles.failed}>
			<p>{query.error.message}</p>
			<Button onPress={() => void query.refetch()}>{t("list.retry")}</Button>
		</div>
	);

	if (section === "ai") {
		// The order of a first setup: a provider, the models, what they write.
		return (
			<>
				<ProvidersSection />
				{settings ? (
					<ModelsSection
						settings={settings}
						onChange={onChange}
						onSaved={onSaved}
					/>
				) : (
					failed
				)}
			</>
		);
	}

	if (!settings) return failed;

	if (section === "data") {
		return (
			<>
				<Group title={t("data.recommendations")} anchor="reading">
					<Row label={t("reading.activity")} help={t("reading.activityHelp")}>
						{(labels) => (
							<Switch
								{...labels}
								isSelected={settings.use_reading_activity}
								onChange={(use_reading_activity) =>
									onChange({ use_reading_activity })
								}
							/>
						)}
					</Row>
					<ResetPreferencesRow />
					<EraseSignalsRow />
				</Group>
				<Group title={t("keepText.title")}>
					<KeepTextRow
						value={settings.keep_text_days}
						onChange={(keep_text_days) => onChange({ keep_text_days })}
					/>
					<Row label={t("account.database")} help={t("account.databaseHelp")}>
						{() => (
							<DownloadButton href="/api/database/download">
								{t("account.downloadDatabase")}
							</DownloadButton>
						)}
					</Row>
				</Group>
				<Group title={t("settings.danger")} anchor="danger">
					<DeleteOutputsRow />
					<ResetFeedoraRow />
				</Group>
			</>
		);
	}

	if (section === "audio") {
		return (
			<>
				<Group title={t("keepAudio.title")}>
					<KeepAudioRow
						value={settings.audio_keep_days}
						onChange={(audio_keep_days) => onChange({ audio_keep_days })}
					/>
				</Group>
				<DeviceVoices settings={settings} />
			</>
		);
	}

	if (section === "sources") {
		return (
			<SourceList>
				<Group title={t("settings.fetching")}>
					<Row
						label={t("settings.fetchInterval")}
						help={t("settings.fetchIntervalHelp")}
					>
						{(labels) => (
							<Select
								{...labels}
								options={FETCH_INTERVALS.map((minutes) => ({
									id: String(minutes),
									label: intervalLabel(minutes),
								}))}
								value={String(settings.fetch_interval_minutes)}
								onChange={(id) =>
									onChange({
										// Ids come from FETCH_INTERVALS.
										fetch_interval_minutes: Number(id) as FetchInterval,
									})
								}
							/>
						)}
					</Row>
				</Group>
				<Group
					title={t("filters.title")}
					description={t("filters.description")}
					isCards
				>
					<FilterRules onSaved={onSaved} />
				</Group>
				<Group title={t("hidden.title")} description={t("hidden.help")}>
					<RecentlyHidden />
				</Group>
				<Group title={t("opml.title")}>
					<Row label={t("opml.import")} help={t("opml.importHelp")}>
						{() => <ImportOpmlButton />}
					</Row>
					<Row label={t("opml.export")} help={exportHelp(webPages)}>
						{() => (
							<DownloadButton href="/api/opml">
								{t("opml.export")}
							</DownloadButton>
						)}
					</Row>
				</Group>
				<SaveToFeedora />
			</SourceList>
		);
	}

	return (
		<>
			<Group title={t("appearance.title")}>
				<Row label={t("settings.theme")}>
					{(labels) => (
						<SegmentedControl
							{...labels}
							options={[
								{ id: "light", label: t("settings.theme.light") },
								{ id: "dark", label: t("settings.theme.dark") },
								{ id: "system", label: t("settings.theme.system") },
							]}
							value={settings.theme}
							onChange={(theme) => onChange({ theme })}
						/>
					)}
				</Row>
				<Row
					label={t("settings.readerSize")}
					help={t("settings.readerSizeHelp")}
				>
					{(labels) => (
						<SegmentedControl
							{...labels}
							options={[
								{ id: "s", label: t("settings.readerSize.s") },
								{ id: "m", label: t("settings.readerSize.m") },
								{ id: "l", label: t("settings.readerSize.l") },
							]}
							value={settings.reader_size}
							onChange={(reader_size) => onChange({ reader_size })}
						/>
					)}
				</Row>
				<Row label={t("settings.pictures")} help={t("settings.picturesHelp")}>
					{(labels) => (
						<Switch
							{...labels}
							isSelected={settings.article_pictures}
							onChange={(article_pictures) => onChange({ article_pictures })}
						/>
					)}
				</Row>
			</Group>
			<DeviceAppearance />
			{/* The status poll, started first, brings the time zone. */}
			<LanguageSection
				settings={settings}
				timeZone={status?.time_zone}
				timeZoneFromEnv={status?.time_zone_from_env ?? true}
				onChange={onChange}
			/>
		</>
	);
}

/** Saves a change at once and shows it before the server answers; a failure
    restores what the server has. */
function useSaveSettings(onSaved: () => void) {
	const queryClient = useQueryClient();
	return useMutation({
		mutationKey: SETTINGS_KEY,
		mutationFn: (change: Change) =>
			api("patch", "/api/settings", { body: change }),
		onMutate: async (change) => {
			await queryClient.cancelQueries({ queryKey: SETTINGS_KEY });
			const previous = queryClient.getQueryData<Settings>(SETTINGS_KEY);
			if (previous) {
				queryClient.setQueryData(SETTINGS_KEY, { ...previous, ...change });
			}
			return { previous };
		},
		onError: (error, change, context) => {
			const previous = context?.previous;
			// Only the keys of this change go back, unless a later change
			// has set them since.
			queryClient.setQueryData<Settings>(SETTINGS_KEY, (current) => {
				if (!current || !previous) return current;
				const restored = { ...current };
				for (const key of Object.keys(change) as (keyof Settings)[]) {
					if (current[key] === change[key]) {
						Object.assign(restored, { [key]: previous[key] });
					}
				}
				return restored;
			});
			// The connection banner reports a server that can't be reached.
			if (!isNetworkError(error)) showToast(t("settings.saveFailed"));
		},
		onSuccess: (_, change) => {
			onSaved();
			if (change.interface_language) applyLanguage(change.interface_language);
			// The app's time zone comes with the status.
			if (change.time_zone) {
				void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
			}
		},
		// Once the last change has settled, the settings reload, so that they
		// show what the server keeps whatever order the answers came in.
		onSettled: () => {
			if (queryClient.isMutating({ mutationKey: SETTINGS_KEY }) === 1) {
				return queryClient.invalidateQueries({ queryKey: SETTINGS_KEY });
			}
		},
	});
}
