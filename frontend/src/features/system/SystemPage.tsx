// SPDX-License-Identifier: AGPL-3.0-only

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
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
	Status,
	TopicSuggestionsJob,
} from "../../lib/apiTypes";
import { IS_DEMO } from "../../lib/demo";
import { hasMessage, plural, t } from "../../lib/i18n";
import { elapsedUnit, formatDate } from "../../lib/time";
import { Button } from "../../ui/Button";
import { Link } from "../../ui/Link";
import { ShowMore, useShownRows } from "../../ui/ShowMore";
import { showToast } from "../../ui/toasts";
import { costLabel, monthTotal, taskName, useUsage } from "../ai/usage";
import { Group, Row } from "../settings/Rows";
import type { PageHeader } from "../settings/SettingsPage";
import { useSettings } from "../settings/useSettings";
import { isUnfetched, sourceName, sourceState } from "../sources/sources";
import { useSources } from "../sources/useSources";
import { toastFailure } from "../status/toastFailure";
import { useStatus } from "../status/useStatus";
import { LICENSE, SOURCE_URL, SUPPORT_URL } from "./about";
import { deviceTimeZone, timeZoneDiffers } from "./notices";
import styles from "./System.module.css";
import { formatSize } from "./size";
import { useSystem } from "./useSystem";

const DATABASE_KEY = ["database"] as const;

/** What the System page says of a browser that is set up (product §7). */
const BROWSER_STATES = {
	ready: "system.browser.ready",
	signing_in: "system.browser.signingIn",
	unreachable: "system.browser.unreachable",
} as const;

/** The System page: notices, the background jobs, the
    database with Compact database, the version, when the server started and
    the recent problems. */
export function SystemPage({ header }: { header: PageHeader }) {
	const status = useStatus().data;
	// The browser, once one is set up.
	const browser = status && status.browser !== "absent" ? status.browser : null;
	const overview = useSystem();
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
				{browser && (
					<Group>
						<Row label={t("system.browser")}>
							{() => (
								<span>
									<span
										className={
											browser === "unreachable" ? styles.bad : styles.value
										}
									>
										{t(BROWSER_STATES[browser])}
									</span>
									{" · "}
									{/* Where its sign-ins are (product §7). */}
									<Link
										href={routeUrl({ view: "settings", section: "browser" })}
									>
										{t("view.settings")}
									</Link>
								</span>
							)}
						</Row>
					</Group>
				)}
				{data && timeZone && (
					<ProblemsGroup problems={data.problems} timeZone={timeZone} />
				)}
				{status && (
					<VersionGroup version={status.version} startedAt={data?.started_at} />
				)}
			</div>
		</>
	);
}

/** About: the version, how long the server has run (once the overview is
    in), the license, and the links to the code and to the donations. */
function VersionGroup({
	version,
	startedAt,
}: {
	version: string;
	startedAt: string | undefined;
}) {
	const { locale } = useLocale();
	return (
		<Group
			level={2}
			title={t("system.about")}
			description={t("system.supportHelp")}
		>
			<Row label={t("system.version")}>
				{() => <span className={styles.value}>{version}</span>}
			</Row>
			{startedAt && (
				<Row label={t("system.runningFor")}>
					{() => (
						<span className={styles.value}>
							{elapsedUnit(startedAt, Date.now(), locale)}
						</span>
					)}
				</Row>
			)}
			<Row label={t("system.license")}>
				{() => <span className={styles.value}>{LICENSE}</span>}
			</Row>
			<Row label={t("system.sourceCode")}>
				{() => (
					<Link href={SOURCE_URL} isExternal>
						github.com/feedoraorg/feedora
					</Link>
				)}
			</Row>
			<Row label={t("system.support")}>
				{() => (
					<Link href={SUPPORT_URL} isExternal>
						GitHub Sponsors
					</Link>
				)}
			</Row>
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
	const lowDiskFree = status.low_disk_free;
	const browserLost = status.browser === "unreachable";
	const failing = status.jobs.filter((job) => job.failing);
	const unfetched = (useSources().data ?? []).filter((source) =>
		isUnfetched(sourceState(source, now)),
	);
	if (
		!zoneDiffers &&
		!secretChanged &&
		!modelChanged &&
		!browserLost &&
		lowDiskFree === null &&
		failing.length === 0 &&
		unfetched.length === 0
	)
		return null;
	return (
		<Group level={2} title={t("system.notices")}>
			{lowDiskFree !== null && (
				<div className={styles.item}>
					<p className={styles.name}>{t("system.diskLow")}</p>
					<p className={styles.detail}>
						{t("system.diskLowHelp", {
							size: formatSize(lowDiskFree, locale),
						})}
					</p>
				</div>
			)}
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
									error: error.detail ?? error.error,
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
			{browserLost && (
				<div className={styles.item}>
					<p className={styles.name}>{t("system.browserLost")}</p>
					<p className={styles.detail}>{t("system.browserLostHelp")}</p>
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
					<p className={styles.detail}>
						<span dir="auto">
							{new Intl.ListFormat(locale).format(unfetched.map(sourceName))}
						</span>
						{" · "}
						<Link href={routeUrl({ view: "sources", id: null })}>
							{t("view.sources")}
						</Link>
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

function LocalAiGroup({
	model,
	backlog,
}: {
	model: EmbeddingModel;
	backlog: number;
}) {
	const { locale } = useLocale();
	return (
		<Group level={2} title={t("system.localAi")}>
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
	const queryClient = useQueryClient();
	const resume = useMutation({
		mutationFn: () => api("post", "/api/system/auto-summaries/resume"),
		onSuccess: () => queryClient.invalidateQueries({ queryKey: ["system"] }),
		onError: (error) => toastFailure(error, t("system.resumeFailed")),
	});
	const on = auto.sources > 0;
	const month = usage.data?.months[0];
	const total = month && monthTotal(month);
	return (
		<Group level={2} title={t("system.ai")}>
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
			<Row
				label={t("models.autoSummaries")}
				help={autoHelp(
					auto,
					settings?.automatic_summaries_per_day ?? 0,
					timeZone,
					locale,
				)}
			>
				{() =>
					on && auto.paused ? (
						<Button
							isDisabled={IS_DEMO}
							isPending={resume.isPending}
							onPress={() => resume.mutate()}
						>
							{t("system.resume")}
						</Button>
					) : (
						<span className={styles.value}>
							{!on
								? t("system.autoOff")
								: auto.limited_until
									? t("system.autoLimited")
									: plural("system.autoOnSources", auto.sources, {
											count: auto.sources.toLocaleString(locale),
										})}
						</span>
					)
				}
			</Row>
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

/** How to turn automatic summaries on, why they are paused or held by
    their daily limit, else how many they wrote in the last 24 hours and
    what their last pass left out. */
function autoHelp(
	{ sources, paused, limited_until, skipped, written }: AutoSummaries,
	perDay: number,
	timeZone: string,
	locale: string,
): string | undefined {
	if (sources === 0) return t("system.autoOffHelp");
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
	const wrote = t("system.autoWritten", {
		count: written.toLocaleString(locale),
	});
	return parts.length
		? t("system.autoWrittenSkipped", {
				written: wrote,
				skipped: t("system.autoSkipped", { list: parts.join(" · ") }),
			})
		: wrote;
}

/** The rules of automatic summaries, in the order the server checks them. */
const SKIP_RULES = [
	"read",
	"failed",
	"summarized",
	"same_story",
	"too_short",
	"too_long",
] as const;

function LoopsGroup({ loops, timeZone }: { loops: Loop[]; timeZone: string }) {
	const { locale } = useLocale();
	const date = (iso: string) => formatDate(iso, timeZone, locale);
	return (
		<Group level={2} title={t("system.loops")}>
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
										error: loop.last_error.detail ?? loop.last_error.error,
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
	const { shown, more, listRef } = useShownRows();
	return (
		<Group
			level={2}
			title={t("system.problems")}
			description={t("system.problemsHelp")}
		>
			{problems.length === 0 ? (
				<p className={styles.item}>{t("system.noProblems")}</p>
			) : (
				<ol ref={listRef} className={styles.list}>
					{problems.slice(0, shown).map((problem, i) => (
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
			{problems.length > shown && (
				<ShowMore
					shown={shown}
					total={problems.length}
					onPress={() => more(shown)}
				/>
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
		onSuccess: (size) => {
			queryClient.setQueryData<DatabaseSize>(DATABASE_KEY, size);
			showToast(t("system.compacted", { size: formatSize(size.size, locale) }));
		},
		onError: (error) => toastFailure(error, t("system.compactFailed")),
	});
	const size = database.data;
	return (
		<Group level={2} title={t("system.database")}>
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
						isDisabled={IS_DEMO || !size}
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

function sizeHelp(
	{ size, unused, free }: DatabaseSize,
	locale: string,
): string {
	const values = {
		size: formatSize(size, locale),
		unused: formatSize(unused, locale),
	};
	const used = unused > 0 ? "system.sizeUnused" : "system.sizeNoneUnused";
	if (free === null) return t(used, values);
	return `${t(used, values)} ${t("system.diskFree", { size: formatSize(free, locale) })}`;
}
