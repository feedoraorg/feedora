import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useId } from "react";
import { api } from "../../lib/api";
import type { Settings } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { Select } from "../../ui/Select";
import { showToast } from "../../ui/toasts";
import { isNetworkError } from "../status/status";
import { useStatus } from "../status/useStatus";
import styles from "./Settings.module.css";
import {
	FETCH_INTERVALS,
	type FetchInterval,
	intervalLabel,
	type Section,
} from "./sections";
import { SETTINGS_KEY, useSettings } from "./useSettings";

type Change = Partial<Settings>;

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
	const timeZone = useStatus().data?.time_zone;

	if (section === "reading") {
		// The status poll, started first, brings the time zone.
		return (
			timeZone && (
				<Group>
					<Row label={t("settings.timeZone")} help={t("settings.timeZoneHelp")}>
						{() => <span className={styles.value}>{timeZone}</span>}
					</Row>
				</Group>
			)
		);
	}

	const settings = query.data;
	if (!settings) {
		// Nothing shows while the settings load: they arrive at once.
		return (
			query.isError && (
				<div className={styles.failed}>
					<p>{query.error.message}</p>
					<Button onPress={() => void query.refetch()}>
						{t("list.retry")}
					</Button>
				</div>
			)
		);
	}

	if (section === "sources") {
		return (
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
		);
	}

	return (
		<Group>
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
			<Row label={t("settings.readerSize")} help={t("settings.readerSizeHelp")}>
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
		</Group>
	);
}

/** A card of settings, with an optional heading. */
function Group({ title, children }: { title?: string; children: ReactNode }) {
	const id = useId();
	return (
		<section className={styles.group} aria-labelledby={title ? id : undefined}>
			{title && (
				<h3 id={id} className={styles.groupTitle}>
					{title}
				</h3>
			)}
			<div className={styles.card}>{children}</div>
		</section>
	);
}

type Labels = { "aria-labelledby": string; "aria-describedby"?: string };

/** One setting: its label and help, and the control, which they name and
    describe. */
function Row({
	label,
	help,
	children,
}: {
	label: string;
	help?: string;
	children: (labels: Labels) => ReactNode;
}) {
	const id = useId();
	return (
		<div className={styles.row}>
			<div className={styles.text}>
				<span id={`${id}-label`} className={styles.label}>
					{label}
				</span>
				{help && (
					<p id={`${id}-help`} className={styles.help}>
						{help}
					</p>
				)}
			</div>
			<div className={styles.control}>
				{children({
					"aria-labelledby": `${id}-label`,
					"aria-describedby": help ? `${id}-help` : undefined,
				})}
			</div>
		</div>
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
		onSuccess: onSaved,
		// Once the last change has settled, the settings reload, so that they
		// show what the server keeps whatever order the answers came in.
		onSettled: () => {
			if (queryClient.isMutating({ mutationKey: SETTINGS_KEY }) === 1) {
				return queryClient.invalidateQueries({ queryKey: SETTINGS_KEY });
			}
		},
	});
}
