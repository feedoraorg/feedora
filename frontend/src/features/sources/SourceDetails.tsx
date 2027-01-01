// SPDX-License-Identifier: AGPL-3.0-only

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
	type FormEvent,
	type ReactNode,
	Suspense,
	useEffect,
	useRef,
	useState,
} from "react";
import { useLocale } from "react-aria-components";
import { routeUrl } from "../../app/router";
import { api } from "../../lib/api";
import type { Source, SourceChange, SourceStats } from "../../lib/apiTypes";
import { IS_DEMO } from "../../lib/demo";
import { sentences, t } from "../../lib/i18n";
import { useEscape } from "../../lib/shortcuts";
import { formatDay } from "../../lib/time";
import { whenOpened } from "../../lib/whenOpened";
import { Bar } from "../../ui/Bar";
import { Button, LinkButton } from "../../ui/Button";
import { Dialog, DialogActions, DialogQuestion } from "../../ui/Dialog";
import { DisabledInDemo } from "../../ui/InDemo";
import { Link } from "../../ui/Link";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { TextField } from "../../ui/TextField";
import { showToast } from "../../ui/toasts";
import { CATEGORIES_KEY } from "../categories/categories";
import { useDiscovery } from "../discovery/discovery";
import { useRules } from "../filters/useFilters";
import { ITEMS_KEY } from "../list/items";
import { BackButton } from "../reader/BackButton";
import { SAVED_SEARCHES_KEY } from "../search/savedSearches";
import { LoadFailed } from "../settings/SettingsPage";
import { STATUS_KEY } from "../status/status";
import { toastFailure } from "../status/toastFailure";
import { useStatus } from "../status/useStatus";
import { AddSourceForm } from "./AddSourceForm";
import { clearMode, type DetailsMode, modeOf } from "./openDetails";
import styles from "./SourceDetails.module.css";
import { SourceIcon } from "./SourceIcon";
import { SourceNotice } from "./SourceNotice";
import {
	arrivedLabel,
	durationLabel,
	feedbackLabel,
	openedLabel,
	useSourceStats,
} from "./sourceStats";
import {
	deleteSummary,
	lastNewLabel,
	SOURCES_KEY,
	sourceName,
} from "./sources";
import { useFetchNow } from "./useFetchNow";
import { useSources } from "./useSources";

// With React Aria's ComboBox, which the initial JavaScript leaves out.
const CategoryField = whenOpened(
	() => import("../categories/CategoryField").then((m) => m.CategoryField),
	LoadFailed,
);

// With React Aria's Switch, in the same chunk as the ComboBox.
const SourceSwitch = whenOpened(
	() => import("../categories/CategoryField").then((m) => m.SourceSwitch),
	// CategoryField, above it, says so.
	() => null,
);

// With the analysis view, which few sources ever need.
const AnalyzeAgain = whenOpened(
	() => import("../discovery/AnalyzeAgain").then((m) => m.AnalyzeAgain),
	LoadFailed,
);

// Built on use, not at load: the interface language's catalog loads after
// this module (lib/language.ts).
const textFromOptions = () =>
	[
		{ id: "page", label: t("sourceDetails.textFrom.page") },
		{ id: "feed", label: t("sourceDetails.textFrom.feed") },
	] as const;

/** A source's details, in the Sources page's pane beside its list, or in
    its place where there is no room: Back, then the details. */
export function SourceDetailsPane({
	id,
	onClose,
}: {
	id: number;
	onClose: () => void;
}) {
	const { data: sources } = useSources();
	const source = sources?.find((source) => source.id === id);
	const [initial] = useState(() => modeOf(id));
	// Taken once shown: a render that waited for code may have read it.
	useEffect(() => {
		clearMode();
	}, []);
	useEscape(onClose);
	return (
		<>
			<Bar>
				<BackButton label={t("sourceDetails.back")} onBack={onClose} />
				<h2 className={styles.title} dir="auto">
					{source ? sourceName(source) : t("sourceDetails.title")}
				</h2>
			</Bar>
			{/* Such as the address of a source since deleted. */}
			{sources && !source && (
				<div className={styles.pane}>
					<p>{t("error.not_found")}</p>
				</div>
			)}
			{source && (
				<div className={styles.pane}>
					<DisabledInDemo note={t("demo.settings")}>
						<SourceDetails
							key={source.id}
							source={source}
							initial={initial}
							onDeleted={onClose}
						/>
					</DisabledInDemo>
				</div>
			)}
		</>
	);
}

/** Saves a change to the source; the list shows it once saved. */
function useChangeSource(id: number) {
	const queryClient = useQueryClient();
	return useMutation({
		mutationFn: (change: SourceChange) =>
			api("patch", "/api/sources/{source_id}", {
				path: { source_id: id },
				body: change,
			}),
		onSuccess: (saved, change) => {
			queryClient.setQueryData<Source[]>(SOURCES_KEY, (sources) =>
				sources?.map((source) => (source.id === id ? saved : source)),
			);
			// A new name changes the order.
			void queryClient.invalidateQueries({ queryKey: SOURCES_KEY });
			if (change.in_stream !== undefined) {
				// Stream, Today and their counts change.
				void queryClient.invalidateQueries({ queryKey: ITEMS_KEY });
				void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
				void queryClient.invalidateQueries({ queryKey: ["neighbors"] });
			}
			if (change.category !== undefined) {
				// Made or left empty, and counted; here, as the dialog may be
				// closed by then.
				void queryClient.invalidateQueries({ queryKey: CATEGORIES_KEY });
				void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
			}
		},
	});
}

/** Rename, edit URL, Article text Page | Feed, Pause or Resume, Fetch now
    and Delete; each change saves at once. */
function SourceDetails({
	source,
	initial,
	onDeleted,
}: {
	source: Source;
	initial: DetailsMode;
	onDeleted: () => void;
}) {
	// One per field, so that each shows the value it is saving.
	const renaming = useChangeSource(source.id);
	const choosing = useChangeSource(source.id);
	const pausing = useChangeSource(source.id);
	const categorizing = useChangeSource(source.id);
	const showing = useChangeSource(source.id);
	const summarizing = useChangeSource(source.id);
	const onError = {
		onError: (error: Error) =>
			toastFailure(error, t("sourceDetails.saveFailed")),
	};
	const [name, setName] = useState(source.custom_title ?? "");
	const [isDeleting, setDeleting] = useState(initial === "delete");
	const [isEditingUrl, setEditingUrl] = useState(initial === "editUrl");
	const { locale } = useLocale();
	const status = useStatus().data;
	const timeZone = status?.time_zone ?? "UTC";
	// Topic suggestions are counted only with a text model set up.
	const isWithoutTextModel = status?.topic_suggestions === null;
	const rules = source.rules;
	const [isAnalyzing, setAnalyzing] = useState(initial === "analyze");
	// Focus returns to Analyze again once the analysis view closes.
	const [wasAnalyzing, setWasAnalyzing] = useState(false);
	const closeAnalysis = () => {
		setAnalyzing(false);
		if (isEditingUrl) closeUrlForm();
		else setWasAnalyzing(true);
	};
	// An analysis of this source's page, started here before, shows again.
	const proposal = useDiscovery(rules !== null).data?.proposal;
	const isAnalyzed = proposal?.source_id === source.id;
	// Focus returns to Edit URL once the address form closes.
	const [wasEditingUrl, setWasEditingUrl] = useState(false);
	const closeUrlForm = () => {
		setEditingUrl(false);
		setWasEditingUrl(true);
	};
	const fetchNow = useFetchNow(source);

	// The name last sent, so that Enter then leaving the field saves once.
	const sentName = useRef(source.custom_title ?? "");
	const rename = (event?: FormEvent) => {
		event?.preventDefault();
		const custom = name.trim();
		if (custom === sentName.current) return;
		const previous = sentName.current;
		sentName.current = custom;
		renaming.mutate(
			{ custom_title: custom },
			{
				onError: (error) => {
					sentName.current = previous;
					onError.onError(error);
				},
			},
		);
	};
	// Closing the details while typing keeps the name too: the field may get
	// no blur as it goes.
	const renameOnClose = useRef(rename);
	renameOnClose.current = rename;
	useEffect(() => () => renameOnClose.current(), []);

	// The value being saved shows at once.
	const textFrom =
		(choosing.isPending && choosing.variables.text_from) || source.text_from;
	const isPaused =
		(pausing.isPending ? pausing.variables.paused : null) ??
		source.status === "paused";

	const isInStream =
		(showing.isPending ? showing.variables.in_stream : null) ??
		source.in_stream;
	const isSummarized =
		(summarizing.isPending ? summarizing.variables.auto_summaries : null) ??
		source.auto_summaries;

	// Saved pages is never fetched: it has no address, text choice or pause.
	const isFeed = source.kind !== "pages";

	if (rules && (isEditingUrl || isAnalyzing || isAnalyzed)) {
		// A page read with rules gets its new address, as its new rules, from
		// an analysis.
		return (
			<Suspense fallback={<p>{t("savedSearch.loading")}</p>}>
				<AnalyzeAgain
					source={source}
					withAddress={isEditingUrl}
					onCancel={closeAnalysis}
					onDone={() => {
						closeAnalysis();
						showToast(t("sourceDetails.analyzed"));
					}}
				/>
			</Suspense>
		);
	}
	if (isEditingUrl) {
		// The same paste and preview as adding a source.
		return (
			<AddSourceForm
				source={source}
				autoFocus
				onCancel={closeUrlForm}
				onAdded={() => {
					closeUrlForm();
					showToast(t("sourceDetails.urlSaved"));
				}}
			/>
		);
	}

	return (
		<>
			{/* What needs a look first, with its way out (product §2). */}
			<SourceNotice source={source} />
			<p className={`${styles.meta} ${styles.kind}`}>
				<SourceIcon kind={source.kind} src={source.icon_url} />
				<span>
					{t(`kind.${source.kind}`)} ·{" "}
					{lastNewLabel(source.last_new_at, Date.now(), timeZone)}
				</span>
			</p>
			{isPaused && <p className={styles.meta}>{t("sourceDetails.paused")}</p>}
			{source.turned_off && (
				<p className={styles.meta}>{t("source.turnedOff")}</p>
			)}
			<div className={styles.buttons}>
				<LinkButton
					href={routeUrl({ view: "source", id: source.id, itemId: null })}
				>
					{t("sourceDetails.openList")}
				</LinkButton>
				{isFeed && (
					<Button
						onPress={() => fetchNow.mutate()}
						isPending={fetchNow.isPending}
						isDisabled={
							IS_DEMO ||
							source.status !== "active" ||
							isPaused ||
							source.turned_off
						}
					>
						{t("sourceDetails.fetchNow")}
					</Button>
				)}
				{rules && (
					<Button autoFocus={wasAnalyzing} onPress={() => setAnalyzing(true)}>
						{t("sourceDetails.analyze")}
					</Button>
				)}
				{/* A gone source is fetched again only with a new address. */}
				{isFeed && source.status !== "gone" && (
					<Button
						onPress={() => pausing.mutate({ paused: !isPaused }, onError)}
					>
						{t(isPaused ? "sourceDetails.resume" : "sourceDetails.pause")}
					</Button>
				)}
				{isFeed && (
					<Button autoFocus={wasEditingUrl} onPress={() => setEditingUrl(true)}>
						{t("sourceDetails.editUrl")}
					</Button>
				)}
			</div>
			<h3 className={styles.group}>{t("sourceDetails.reading")}</h3>
			<form className={styles.name} onSubmit={rename}>
				<TextField
					label={t("sourceDetails.name")}
					description={t(
						rules
							? "sourceDetails.nameHelpWeb"
							: isFeed
								? "sourceDetails.nameHelp"
								: "sourceDetails.nameHelpPages",
						{
							title: source.feed_title,
						},
					)}
					placeholder={source.feed_title}
					value={name}
					onChange={setName}
					onBlur={() => rename()}
					autoComplete="off"
				/>
			</form>
			{isFeed && (
				<>
					<div className={styles.field}>
						<span className={styles.label}>{t("sourceDetails.address")}</span>
						<span className={styles.url} dir="ltr">
							{source.url}
						</span>
						{rules && (
							<span className={styles.help}>
								{sentences(
									t("sourceDetails.rules", {
										model: rules.model,
										date: formatDay(rules.written_at, timeZone, locale),
									}),
									rules.finds_fewer && t("sourceDetails.findsFewer"),
								)}
							</span>
						)}
					</div>
					<Suspense fallback={null}>
						<CategoryField
							categoryId={source.category_id}
							onSave={(category, onFailed) =>
								categorizing.mutate(
									{ category },
									{
										onError: (error) => {
											onFailed();
											onError.onError(error);
										},
									},
								)
							}
						/>
						<SourceSwitch
							id={`in-stream-${source.id}`}
							label={t("sourceDetails.inStream")}
							help={t("sourceDetails.inStreamHelp")}
							isSelected={isInStream}
							onChange={(on) => showing.mutate({ in_stream: on }, onError)}
						/>
					</Suspense>
					{/* Only where an entry links to a page to read: never a
					    video or a post, whose page holds no text (its kind's
					    `text_choice`). */}
					{source.text_choice && (
						<div className={styles.field}>
							<span id={`text-from-${source.id}`} className={styles.label}>
								{t("sourceDetails.textFrom")}
							</span>
							<SegmentedControl
								aria-labelledby={`text-from-${source.id}`}
								aria-describedby={`text-from-help-${source.id}`}
								options={textFromOptions()}
								value={textFrom}
								onChange={(value) =>
									choosing.mutate({ text_from: value }, onError)
								}
							/>
							<span id={`text-from-help-${source.id}`} className={styles.help}>
								{t("sourceDetails.textFromHelp")}
							</span>
						</div>
					)}
					<h3 className={styles.group}>{t("sourceDetails.ai")}</h3>
					<Suspense fallback={null}>
						<SourceSwitch
							id={`auto-summaries-${source.id}`}
							label={t("sourceDetails.autoSummaries")}
							help={
								isSummarized && isWithoutTextModel
									? sentences(
											t("sourceDetails.autoSummariesHelp"),
											t("sourceDetails.autoSummariesWaiting"),
										)
									: t("sourceDetails.autoSummariesHelp")
							}
							isSelected={isSummarized}
							onChange={(on) =>
								summarizing.mutate({ auto_summaries: on }, onError)
							}
						/>
					</Suspense>
					<OwnRules id={source.id} />
				</>
			)}
			<SourceFigures source={source} isFeed={isFeed} />
			<div className={styles.buttons}>
				<Button variant="dangerOutline" onPress={() => setDeleting(true)}>
					{t("sourceDetails.delete")}
				</Button>
			</div>
			{/* Mounted while open only, so that it counts again each time. */}
			{isDeleting && (
				<DeleteSource
					source={source}
					onClose={() => setDeleting(false)}
					onDeleted={onDeleted}
				/>
			)}
		</>
	);
}

/** The filter rules limited to this source alone, which go with it, and
    the way to all of them. */
function OwnRules({ id }: { id: number }) {
	const rules = useRules().data;
	const own =
		rules?.filter(
			({ scope }) => scope.sources.length === 1 && scope.sources[0] === id,
		).length ?? 0;
	return (
		<p className={styles.help}>
			{own > 0 && `${t("sourceDetails.ownRules", { count: own })} · `}
			<Link href="/settings#filters" className={styles.link}>
				{t("filters.title")}
			</Link>
		</p>
	);
}

/** "Last 30 days": what the source brought and what became of it. The rows
    show at once, so the fields below don't move as the figures arrive. */
function SourceFigures({
	source,
	isFeed,
}: {
	source: Source;
	isFeed: boolean;
}) {
	const { locale } = useLocale();
	const stats = useSourceStats();
	if (stats.isError) {
		return <p className={styles.meta}>{t("sourceStats.failed")}</p>;
	}
	const figures = stats.data?.find((figures) => figures.id === source.id);
	const value = (label: (figures: SourceStats) => string) =>
		figures ? label(figures) : "…";
	const count = (figure: number) => figure.toLocaleString(locale);
	const rows: [string, ReactNode][] = [
		[
			t(isFeed ? "sourceStats.arrived" : "sourceStats.arrivedPages"),
			value((f) => arrivedLabel(f, locale)),
		],
	];
	// Filters never hide a saved page.
	if (isFeed) {
		const hidden = value((f) => count(f.hidden));
		const link = (
			<Link href="/settings#hidden" className={styles.link}>
				{hidden}
			</Link>
		);
		rows.push([t("sourceStats.hidden"), figures?.hidden ? link : hidden]);
	}
	rows.push(
		[t("sourceStats.opened"), value((f) => openedLabel(f, locale))],
		[t("sourceStats.readTime"), value((f) => durationLabel(f.read_seconds))],
		[t("sourceStats.feedback"), value((f) => feedbackLabel(f, locale))],
		[t("sourceStats.starred"), value((f) => count(f.starred))],
	);
	return (
		<section
			className={styles.figures}
			aria-labelledby={`figures-${source.id}`}
		>
			<h3 id={`figures-${source.id}`} className={styles.label}>
				{t("sourceStats.title")}
			</h3>
			<dl>
				{rows.map(([label, figure]) => (
					<div key={label}>
						<dt>{label}</dt>
						<dd>{figure}</dd>
					</div>
				))}
			</dl>
		</section>
	);
}

/** The confirmation, with what goes ("312 articles, 4 starred"). */
function DeleteSource({
	source,
	onClose,
	onDeleted,
}: {
	source: Source;
	onClose: () => void;
	onDeleted?: () => void;
}) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const counts = useQuery({
		queryKey: ["delete-preview", source.id],
		queryFn: ({ signal }) =>
			api("get", "/api/sources/{source_id}/delete-preview", {
				signal,
				path: { source_id: source.id },
			}),
		gcTime: 0,
	});
	const remove = useMutation({
		mutationFn: () =>
			api("delete", "/api/sources/{source_id}", {
				path: { source_id: source.id },
			}),
		onSuccess: () => {
			onDeleted?.();
			showToast(t("sourceDetails.deleted", { name: sourceName(source) }));
			// Its articles leave every list and count.
			void queryClient.invalidateQueries({ queryKey: SOURCES_KEY });
			void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
			void queryClient.invalidateQueries({ queryKey: ITEMS_KEY });
			// The saved searches limited to it are gone.
			void queryClient.invalidateQueries({ queryKey: SAVED_SEARCHES_KEY });
			// A category it was the last of is gone.
			void queryClient.invalidateQueries({ queryKey: CATEGORIES_KEY });
		},
		onError: (error) => toastFailure(error, t("sourceDetails.deleteFailed")),
	});

	return (
		<Dialog
			title={t("sourceDetails.delete.title", { name: sourceName(source) })}
			role="alertdialog"
			isOpen
			onOpenChange={(isOpen) => isOpen || onClose()}
		>
			{(close) => (
				<>
					<DialogQuestion isLive>
						{counts.data
							? deleteSummary(counts.data, locale)
							: counts.isError
								? counts.error.message
								: t("sourceDetails.delete.loading")}
					</DialogQuestion>
					<DialogActions>
						<Button onPress={close} isDisabled={remove.isPending}>
							{t("dialog.cancel")}
						</Button>
						<Button
							variant="danger"
							onPress={() => remove.mutate()}
							isDisabled={!counts.data}
							isPending={remove.isPending}
						>
							{t("sourceDetails.delete.confirm")}
						</Button>
					</DialogActions>
				</>
			)}
		</Dialog>
	);
}
