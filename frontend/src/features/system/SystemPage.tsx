import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useLocale } from "react-aria-components";
import { routeUrl } from "../../app/router";
import { api, problemMessage } from "../../lib/api";
import type {
	AutoSummaries,
	DatabaseSize,
	EmbeddingModel,
	Loop,
	PromptVersion,
	RecentProblem,
	Source,
	SourceFetches,
	SourceStats,
	Status,
	TopicSuggestionsJob,
} from "../../lib/apiTypes";
import { hasMessage, plural, t } from "../../lib/i18n";
import { formatDate } from "../../lib/time";
import { Button } from "../../ui/Button";
import { Link } from "../../ui/Link";
import { showToast } from "../../ui/toasts";
import { costLabel, monthTotal, taskName, useUsage } from "../ai/usage";
import { Group, Row } from "../settings/Rows";
import type { PageHeader } from "../settings/SettingsPage";
import { useSettings } from "../settings/useSettings";
import { SourceIcon } from "../sources/SourceIcon";
import { statsLine, useSourceStats } from "../sources/sourceStats";
import { sourceName, sourceState } from "../sources/sources";
import { useSources } from "../sources/useSources";
import { isNetworkError, STATUS_INTERVAL } from "../status/status";
import { useStatus } from "../status/useStatus";
import { deviceTimeZone, timeZoneDiffers } from "./notices";
import styles from "./System.module.css";
import { formatSize } from "./size";

const DATABASE_KEY = ["database"] as const;
const SYSTEM_KEY = ["system"] as const;

/** Recent problems shown before "Show all". */
const FIRST_PROBLEMS = 50;

/** The System page: notices, each source's fetches, the background jobs, the
    database with Compact database, the version, when the server started and
    the recent problems. */
export function SystemPage({ header }: { header: PageHeader }) {
	const status = useStatus().data;
	const overview = useQuery({
		queryKey: SYSTEM_KEY,
		queryFn: ({ signal }) => api("get", "/api/system", { signal }),
		refetchInterval: STATUS_INTERVAL,
	});
	const data = overview.data;
	const timeZone = status?.time_zone;
	return (
		<>
			{header()}
			<div className={styles.body}>
				{status && <Notices status={status} loops={data?.loops} />}
				{overview.isError && (
					<p className={styles.failed}>
						{t("system.loadFailed", { error: overview.error.message })}
					</p>
				)}
				{data && timeZone && (
					<>
						<SourcesGroup fetches={data.sources} timeZone={timeZone} />
						<LoopsGroup loops={data.loops} timeZone={timeZone} />
						<LocalAiGroup
							model={data.embedding_model}
							backlog={
								data.loops.find((loop) => loop.name === "embed")?.backlog ?? 0
							}
						/>
						<AiGroup
							prompts={data.prompts}
							auto={data.auto_summaries}
							topics={data.topic_suggestions}
							timeZone={timeZone}
						/>
					</>
				)}
				<DatabaseGroup />
				{status && (
					<VersionGroup
						version={status.version}
						startedAt={data?.started_at}
						timeZone={status.time_zone}
					/>
				)}
				{data && timeZone && (
					<ProblemsGroup problems={data.problems} timeZone={timeZone} />
				)}
			</div>
		</>
	);
}

/** The version and when the server started, once the overview is in. */
function VersionGroup({
	version,
	startedAt,
	timeZone,
}: {
	version: string;
	startedAt: string | undefined;
	timeZone: string;
}) {
	const { locale } = useLocale();
	return (
		<Group>
			<Row label={t("system.version")}>
				{() => <span className={styles.value}>{version}</span>}
			</Row>
			{startedAt && (
				<Row label={t("system.runningSince")}>
					{() => (
						<span className={styles.value}>
							{formatDate(startedAt, timeZone, locale)}
						</span>
					)}
				</Row>
			)}
		</Group>
	);
}

/** A background job's name. */
function loopName(name: string): string {
	const key = `system.loop.${name}`;
	return hasMessage(key) ? t(key) : name;
}

/** What needs action, the reasons for the sidebar's dot first: each job
    whose last pass failed, with its error once the overview (`loops`) is
    in. Then the sources that can't be fetched. */
function Notices({ status, loops }: { status: Status; loops?: Loop[] }) {
	const { locale } = useLocale();
	const now = Date.now();
	const device = deviceTimeZone();
	const zoneDiffers = timeZoneDiffers(status.time_zone, device, now);
	const secretChanged = status.secret_changed_at;
	const modelChanged = status.embedding_model_changed;
	const failing = status.jobs.filter((job) => job.failing);
	const unfetched = (useSources().data ?? []).filter(
		(source) => sourceState(source, now) === "failing",
	);
	if (
		!zoneDiffers &&
		!secretChanged &&
		!modelChanged &&
		failing.length === 0 &&
		unfetched.length === 0
	)
		return null;
	return (
		<Group title={t("system.notices")}>
			{failing.map(({ name }) => {
				const error = loops?.find((loop) => loop.name === name)?.last_error;
				return (
					<div key={name} className={styles.item}>
						<div className={styles.heading}>
							<span className={styles.name}>{loopName(name)}</span>
							<span className={styles.bad}>{t("system.failing")}</span>
						</div>
						{error && (
							<p className={styles.error}>
								{t("system.lastError", {
									time: formatDate(error.at, status.time_zone, locale),
									error: error.error,
								})}
							</p>
						)}
					</div>
				);
			})}
			{modelChanged && (
				<div className={styles.item}>
					<p className={styles.name}>{t("system.modelChanged")}</p>
					<p className={styles.detail}>{t("system.modelChangedHelp")}</p>
					<pre className={styles.command}>
						<code>docker exec -it feedora feedora reset-embeddings</code>
					</pre>
				</div>
			)}
			{secretChanged && (
				<div className={styles.item}>
					<p className={styles.name}>{t("system.secretChanged")}</p>
					<p className={styles.detail}>
						{t("system.secretChangedHelp", {
							time: formatDate(secretChanged, status.time_zone, locale),
						})}
					</p>
				</div>
			)}
			{unfetched.length > 0 && (
				<div className={styles.item}>
					<p className={styles.name}>
						{plural("system.unfetched", unfetched.length)}
					</p>
					<p className={styles.detail} dir="auto">
						{new Intl.ListFormat(locale).format(unfetched.map(sourceName))}
					</p>
				</div>
			)}
			{zoneDiffers && (
				<div className={styles.item}>
					<p className={styles.name}>{t("system.timeZone")}</p>
					<p className={styles.detail}>
						{t(
							status.time_zone_from_env
								? "system.timeZoneFromEnvHelp"
								: "system.timeZoneHelp",
							{ app: status.time_zone, device },
						)}
					</p>
				</div>
			)}
		</Group>
	);
}

function SourcesGroup({
	fetches,
	timeZone,
}: {
	fetches: SourceFetches[];
	timeZone: string;
}) {
	const { locale } = useLocale();
	const sources = useSources().data;
	const stats = useSourceStats().data;
	if (!sources) return null;
	const byId = new Map(fetches.map((f) => [f.id, f]));
	const statsById = new Map(stats?.map((s) => [s.id, s]));
	const now = Date.now();
	return (
		<Group title={t("system.sources")}>
			{sources.length === 0 ? (
				<p className={styles.item}>{t("system.noSources")}</p>
			) : (
				<ul className={styles.list}>
					{sources.map((source) => (
						<SourceItem
							key={source.id}
							source={source}
							fetches={byId.get(source.id)}
							stats={statsById.get(source.id)}
							state={sourceState(source, now)}
							timeZone={timeZone}
							locale={locale}
						/>
					))}
				</ul>
			)}
		</Group>
	);
}

function SourceItem({
	source,
	fetches,
	stats,
	state,
	timeZone,
	locale,
}: {
	source: Source;
	fetches: SourceFetches | undefined;
	stats: SourceStats | undefined;
	state: ReturnType<typeof sourceState>;
	timeZone: string;
	locale: string;
}) {
	// Saved pages is never fetched: it has no fetch to report.
	const lastFetch =
		source.kind === "pages"
			? null
			: fetches?.last_fetch_at
				? t("system.lastFetch", {
						time: formatDate(fetches.last_fetch_at, timeZone, locale),
					})
				: t("system.neverFetched");
	const articles = fetches?.articles ?? 0;
	return (
		<li className={styles.item}>
			<div className={styles.heading}>
				<SourceIcon kind={source.kind} src={source.icon_url} />
				<Link
					href={routeUrl({ view: "source", id: source.id, itemId: null })}
					className={styles.name}
				>
					<span dir="auto">{sourceName(source)}</span>
				</Link>
				{state && (
					<span className={state === "failing" ? styles.bad : styles.badge}>
						{t(`source.${state}`)}
					</span>
				)}
			</div>
			<p className={styles.detail}>
				{lastFetch && `${lastFetch} · `}
				{plural("system.articles", articles, {
					count: articles.toLocaleString(locale),
				})}
			</p>
			{stats && <p className={styles.detail}>{statsLine(stats, locale)}</p>}
			{fetches?.as_browser && (
				<p className={styles.detail}>{t("system.asBrowser")}</p>
			)}
			{source.last_error && (
				<p className={state === "failing" ? styles.error : styles.detail}>
					{source.last_error}
				</p>
			)}
		</li>
	);
}

/** The embedding model, its license and the articles it embedded. */
function LocalAiGroup({
	model,
	backlog,
}: {
	model: EmbeddingModel;
	backlog: number;
}) {
	const { locale } = useLocale();
	return (
		<Group title={t("system.localAi")}>
			<Row
				label={t("system.model")}
				help={
					model.folder === null
						? undefined
						: t("system.modelFolder", { folder: model.folder })
				}
			>
				{() => <span className={styles.value}>{model.name}</span>}
			</Row>
			<Row label={t("system.vectors")} help={t("system.vectorsHelp")}>
				{() => (
					<span className={styles.value}>
						{plural("system.articles", model.vectors, {
							count: model.vectors.toLocaleString(locale),
						})}
						{backlog > 0 &&
							` · ${t("system.backlog", { count: backlog.toLocaleString(locale) })}`}
					</span>
				)}
			</Row>
			{model.license && (
				<div className={styles.item}>
					<p className={styles.detail}>{t("system.modelLicense")}</p>
					{/* The license notice stays in its own language. */}
					<p className={styles.license} lang="en">
						{model.license}
					</p>
				</div>
			)}
		</Group>
	);
}

/** This month's AI usage and the prompt versions. */
function AiGroup({
	prompts,
	auto,
	topics,
	timeZone,
}: {
	prompts: PromptVersion[];
	auto: AutoSummaries;
	topics: TopicSuggestionsJob;
	timeZone: string;
}) {
	const { locale } = useLocale();
	const usage = useUsage();
	const settings = useSettings().data;
	const on = settings?.automatic_summaries;
	const month = usage.data?.months[0];
	const total = month && monthTotal(month);
	return (
		<Group title={t("system.ai")}>
			<Row
				label={t("system.aiUsage")}
				help={
					usage.isError
						? t("usage.failed", { error: usage.error.message })
						: undefined
				}
			>
				{() =>
					total && (
						<span className={styles.value}>
							{plural("system.aiUsageValue", total.calls, {
								count: total.calls.toLocaleString(locale),
								cost: costLabel(total, locale),
							})}
						</span>
					)
				}
			</Row>
			{/* Settings load with the app: missing, the shell already says why. */}
			{on !== undefined && (
				<Row
					label={t("models.autoSummaries")}
					help={autoHelp(
						on,
						auto,
						settings?.automatic_summaries_per_day ?? 0,
						timeZone,
						locale,
					)}
				>
					{() => (
						<span className={on && auto.paused ? styles.bad : styles.value}>
							{t(
								!on
									? "system.autoOff"
									: auto.paused
										? "system.autoPaused"
										: auto.limited_until
											? "system.autoLimited"
											: "system.autoOn",
							)}
						</span>
					)}
				</Row>
			)}
			{settings && (
				<Row
					label={t("models.autoTopics")}
					help={
						settings.topic_suggestions_auto && topics.paused
							? t("system.autoTopicsPausedHelp", {
									error: problemMessage(
										topics.paused.code,
										topics.paused.detail,
										null,
									),
								})
							: undefined
					}
				>
					{() => {
						const on = settings.topic_suggestions_auto;
						return (
							<span className={on && topics.paused ? styles.bad : styles.value}>
								{t(
									!on
										? "system.autoTopicsOff"
										: topics.paused
											? "system.autoPaused"
											: "system.autoTopicsOn",
								)}
							</span>
						);
					}}
				</Row>
			)}
			<Row label={t("system.prompts")} help={t("system.promptsHelp")}>
				{() => (
					<dl className={styles.prompts}>
						{prompts.map((prompt) => (
							<div key={prompt.task}>
								<dt>{taskName(prompt.task)}</dt>
								<dd>
									<code>{prompt.hash}</code>
								</dd>
							</div>
						))}
					</dl>
				)}
			</Row>
		</Group>
	);
}

/** Why automatic summaries are paused or held by their daily limit, else
    what their last pass left out. */
function autoHelp(
	on: boolean,
	{ paused, limited_until, skipped }: AutoSummaries,
	perDay: number,
	timeZone: string,
	locale: string,
): string | undefined {
	if (!on) return undefined;
	if (paused) {
		return t("system.autoPausedHelp", {
			error: problemMessage(paused.code, paused.detail, null),
		});
	}
	if (limited_until) {
		return t("system.autoLimitedHelp", {
			count: perDay.toLocaleString(locale),
			time: formatDate(limited_until, timeZone, locale),
		});
	}
	const parts = SKIP_RULES.flatMap((rule) => {
		const count = skipped[rule] ?? 0;
		return count > 0
			? [
					plural(`system.skipped.${rule}`, count, {
						count: count.toLocaleString(locale),
					}),
				]
			: [];
	});
	return parts.length
		? t("system.autoSkipped", { list: parts.join(" · ") })
		: undefined;
}

/** The rules of automatic summaries, in the order the server checks them. */
const SKIP_RULES = [
	"read",
	"failed",
	"below_floor",
	"summarized",
	"same_story",
	"too_short",
] as const;

function LoopsGroup({ loops, timeZone }: { loops: Loop[]; timeZone: string }) {
	const { locale } = useLocale();
	const date = (iso: string) => formatDate(iso, timeZone, locale);
	return (
		<Group title={t("system.loops")}>
			<ul className={styles.list}>
				{loops.map((loop) => {
					return (
						<li key={loop.name} className={styles.item}>
							<div className={styles.heading}>
								<span className={styles.name}>{loopName(loop.name)}</span>
								{loop.failing && (
									<span className={styles.bad}>{t("system.failing")}</span>
								)}
							</div>
							<p className={styles.detail}>
								{loop.last_run
									? t("system.lastRun", { time: date(loop.last_run) })
									: t("system.neverRun")}
								{loop.backlog > 0 &&
									` · ${t("system.backlog", { count: loop.backlog.toLocaleString(locale) })}`}
							</p>
							{loop.last_error && (
								<p className={loop.failing ? styles.error : styles.detail}>
									{t("system.lastError", {
										time: date(loop.last_error.at),
										error: loop.last_error.error,
									})}
								</p>
							)}
						</li>
					);
				})}
			</ul>
		</Group>
	);
}

function ProblemsGroup({
	problems,
	timeZone,
}: {
	problems: RecentProblem[];
	timeZone: string;
}) {
	const { locale } = useLocale();
	const [showAll, setShowAll] = useState(false);
	const shown = showAll ? problems : problems.slice(0, FIRST_PROBLEMS);
	return (
		<Group title={t("system.problems")} description={t("system.problemsHelp")}>
			{problems.length === 0 ? (
				<p className={styles.item}>{t("system.noProblems")}</p>
			) : (
				<ol className={styles.list}>
					{shown.map((problem, i) => (
						// Rows hold no state, so a key that shifts when new problems
						// come first only re-renders them.
						// biome-ignore lint/suspicious/noArrayIndexKey: see above
						<li key={i} className={styles.item}>
							<p className={styles.problemHead}>
								<span
									className={
										problem.level === "WARNING" ? styles.badge : styles.bad
									}
								>
									{problem.level}
								</span>
								<time dateTime={problem.time}>
									{formatDate(problem.time, timeZone, locale)}
								</time>
								<span>{problem.module}</span>
							</p>
							<p className={styles.message}>
								{problem.message}
								{problem.error && ` (${problem.error})`}
							</p>
							{Object.keys(problem.fields).length > 0 && (
								<p className={styles.fields}>
									{Object.entries(problem.fields)
										.map(([key, value]) => `${key}=${value}`)
										.join(" ")}
								</p>
							)}
						</li>
					))}
				</ol>
			)}
			{!showAll && problems.length > FIRST_PROBLEMS && (
				<div className={styles.item}>
					<Button onPress={() => setShowAll(true)}>
						{t("system.showAllProblems", {
							count: problems.length.toLocaleString(locale),
						})}
					</Button>
				</div>
			)}
		</Group>
	);
}

function DatabaseGroup() {
	const { locale } = useLocale();
	const queryClient = useQueryClient();
	const database = useQuery({
		queryKey: DATABASE_KEY,
		queryFn: ({ signal }) => api("get", "/api/database", { signal }),
	});
	const compact = useMutation({
		mutationFn: () => api("post", "/api/database/compact"),
		networkMode: "always",
		onSuccess: (size) => {
			queryClient.setQueryData<DatabaseSize>(DATABASE_KEY, size);
			showToast(t("system.compacted", { size: formatSize(size.size, locale) }));
		},
		onError: (error) => {
			// The connection banner tells of a lost connection.
			if (!isNetworkError(error)) showToast(t("system.compactFailed"));
		},
	});
	const size = database.data;
	return (
		<Group title={t("system.database")}>
			<Row
				label={t("system.size")}
				help={
					size
						? sizeHelp(size, locale)
						: database.isError
							? t("system.sizeFailed", { error: database.error.message })
							: undefined
				}
			>
				{() => (
					<Button
						isDisabled={!size}
						isPending={compact.isPending}
						onPress={() => compact.mutate()}
					>
						{t("system.compact")}
					</Button>
				)}
			</Row>
		</Group>
	);
}

function sizeHelp({ size, unused }: DatabaseSize, locale: string): string {
	const values = {
		size: formatSize(size, locale),
		unused: formatSize(unused, locale),
	};
	return unused > 0
		? t("system.sizeUnused", values)
		: t("system.sizeNoneUnused", values);
}
