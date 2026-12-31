// SPDX-License-Identifier: AGPL-3.0-only

import {
	memo,
	type ReactNode,
	useDeferredValue,
	useMemo,
	useRef,
	useState,
} from "react";
import { useLocale } from "react-aria-components";
import { useBackFocus } from "../../app/backFocus";
import { type ReaderPhase, useKept } from "../../app/readerPhase";
import { openView, routeUrl } from "../../app/router";
import type { Category, Source } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { ShortcutsOff } from "../../lib/shortcuts";
import { timeSince } from "../../lib/time";
import { DownloadButton } from "../../ui/Button";
import { DisabledInDemo } from "../../ui/InDemo";
import { Link } from "../../ui/Link";
import { SearchField } from "../../ui/SearchField";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { useCategories } from "../categories/categories";
import list from "../list/ItemList.module.css";
import type { PageHeader } from "../settings/SettingsPage";
import { useSystem } from "../system/useSystem";
import { AddSourceButton } from "./AddSourceButton";
import { ImportOpmlButton } from "./OpmlImport";
import { SourceDetailsPane } from "./SourceDetails";
import { SourceIcon } from "./SourceIcon";
import styles from "./SourcesPage.module.css";
import {
	isUnfetched,
	type SourceState,
	sourceName,
	sourceState,
} from "./sources";
import { useSources } from "./useSources";

type Show = "all" | "problems" | "paused";

/** A source as its row shows it and the filter finds it. */
type Entry = {
	source: Source;
	state: SourceState | null;
	/** Its name and address in lower case. */
	name: string;
	url: string;
	/** Its site refuses feed readers and is asked as a browser. */
	asBrowser: boolean;
	/** How long ago it was last fetched, as said. */
	fetched: string | null;
};

export type SourcesPageProps = {
	header: PageHeader;
	backToTop: ReactNode;
	/** The list pane's look, as every list's (product §5, Layout). */
	className?: string;
	/** The source whose details are open, at `/sources/12`. */
	openId: number | null;
	/** The details pane's look, and its content's, as the reader's. */
	paneClassName?: string;
	frameClassName?: string;
	phase: ReaderPhase;
};

/** The Sources page (product §2): every source, grouped by category, with
    its last fetch, its new articles and what needs a look, to filter by
    name or address and by All | Problems | Paused. A source opens its
    details in the pane beside the list, as an article opens. */
export function SourcesPage({
	header,
	backToTop,
	className,
	openId,
	paneClassName,
	frameClassName,
	phase,
}: SourcesPageProps) {
	// While the pane slides out, it keeps the details it showed.
	const shownId = useKept(openId, phase);
	const isClosing = phase === "closing";
	const close = () => openView({ view: "sources", id: null });
	return (
		<>
			<SourceList
				header={header}
				backToTop={backToTop}
				className={className}
				openId={openId}
			/>
			<section
				className={paneClassName}
				aria-label={t("sourceDetails.title")}
				data-pane="reader"
			>
				<ShortcutsOff value={isClosing}>
					<div className={frameClassName} inert={isClosing}>
						{shownId !== null && (
							<SourceDetailsPane key={shownId} id={shownId} onClose={close} />
						)}
					</div>
				</ShortcutsOff>
			</section>
		</>
	);
}

function isShown({ source, state }: Entry, kind: Show): boolean {
	if (kind === "all") return true;
	return kind === "problems" ? isUnfetched(state) : source.status === "paused";
}

function SourceList({
	header,
	backToTop,
	className,
	openId,
}: Pick<SourcesPageProps, "header" | "backToTop" | "className" | "openId">) {
	const sources = useSources().data;
	const categories = useCategories().data;
	const { data: system, dataUpdatedAt } = useSystem();
	const fetches = system?.sources;
	// Asked again each minute, which moves the times on.
	const now = dataUpdatedAt || Date.now();
	const { locale } = useLocale();
	const [query, setQuery] = useState("");
	const [show, setShow] = useState<Show>("all");
	const pane = useRef<HTMLElement>(null);
	useBackFocus(openId, pane, (id) => `a[href="/sources/${id}"]`);
	// What each row shows and is found by: worked out again when the sources or
	// their fetches change and each minute, not for each letter typed.
	const entries = useMemo(() => {
		const byId = new Map(fetches?.map((fetch) => [fetch.id, fetch]));
		return (sources ?? []).map((source): Entry => {
			const fetch = byId.get(source.id);
			return {
				source,
				state: sourceState(source, now),
				name: sourceName(source).toLocaleLowerCase(locale),
				url: source.url.toLocaleLowerCase(locale),
				asBrowser: fetch?.as_browser ?? false,
				// Saved pages is never fetched.
				fetched:
					source.kind !== "pages" && fetch?.last_fetch_at
						? timeSince(fetch.last_fetch_at, now, locale)
						: null,
			};
		});
	}, [sources, fetches, now, locale]);
	const count = (kind: Show) =>
		entries.filter((entry) => isShown(entry, kind)).length;
	// The rows follow the typing once the browser has time for them, so a
	// letter shows at once however many there are.
	const words = useDeferredValue(query).trim().toLocaleLowerCase(locale);
	const grouped = useMemo(
		() =>
			groups(
				entries.filter(
					(entry) =>
						isShown(entry, show) &&
						(entry.name.includes(words) || entry.url.includes(words)),
				),
				categories,
			),
		[entries, show, words, categories],
	);
	const tab = (kind: Show, label: string) => ({
		id: kind,
		label: `${label} ${count(kind)}`,
	});
	return (
		<section ref={pane} className={className} aria-label={t("view.sources")}>
			{header(
				<AddSourceButton
					onAdded={(source) => openView({ view: "sources", id: source.id })}
				/>,
			)}
			<div className={styles.tools}>
				<SearchField
					label={t("sources.filter")}
					placeholder={t("sources.filter")}
					value={query}
					onChange={setQuery}
				/>
				<SegmentedControl
					label={t("sources.show")}
					options={[
						tab("all", t("list.filter.all")),
						tab("problems", t("sources.problems")),
						tab("paused", t("source.paused")),
					]}
					value={show}
					onChange={setShow}
				/>
			</div>
			{sources && sources.length > 0 && grouped.length === 0 && (
				<p role="status" className={list.empty}>
					{t("sources.none")}
				</p>
			)}
			{grouped.map(([name, members]) => (
				<section key={name} className={styles.group} aria-label={name}>
					<h2 className={styles.heading}>{name}</h2>
					<ul className={list.items}>
						{members.map(({ source, state, fetched, asBrowser }) => (
							<SourceRow
								key={source.id}
								source={source}
								state={state}
								fetched={fetched}
								asBrowser={asBrowser}
								isOpen={source.id === openId}
							/>
						))}
					</ul>
				</section>
			))}
			{sources && (
				<div className={styles.opml}>
					<DisabledInDemo>
						<ImportOpmlButton />
						<DownloadButton href="/api/opml">{t("opml.export")}</DownloadButton>
					</DisabledInDemo>
					<p>{t("opml.exportHelp")}</p>
				</div>
			)}
			{backToTop}
		</section>
	);
}

/** The sources by category, A-Z, then those without one, then Saved
    pages. */
function groups(
	entries: Entry[],
	categories: Category[] | undefined,
): [string, Entry[]][] {
	const named = [...(categories ?? [])].sort((a, b) =>
		a.name.localeCompare(b.name),
	);
	const result: [string, Entry[]][] = named.map((category) => [
		category.name,
		entries.filter(
			({ source }) =>
				source.category_id === category.id && source.kind !== "pages",
		),
	]);
	const known = new Set(named.map((category) => category.id));
	result.push([
		t("sources.noCategory"),
		entries.filter(
			({ source }) =>
				source.kind !== "pages" &&
				(source.category_id === null || !known.has(source.category_id)),
		),
	]);
	result.push([
		t("kind.pages"),
		entries.filter(({ source }) => source.kind === "pages"),
	]);
	return result.filter(([, members]) => members.length > 0);
}

/** Memoized: typing in the filter renders none of the rows that stay. */
const SourceRow = memo(function SourceRow({
	source,
	state,
	fetched,
	asBrowser,
	isOpen,
}: Pick<Entry, "source" | "state" | "fetched" | "asBrowser"> & {
	isOpen: boolean;
}) {
	const { locale } = useLocale();
	// What needs a look stands out.
	const tags: { label: string; isBad?: boolean }[] = [];
	if (state)
		tags.push({ label: t(`source.${state}`), isBad: isUnfetched(state) });
	if (!source.in_stream) tags.push({ label: t("source.notInStream") });
	if (source.auto_summaries) tags.push({ label: t("source.autoSummary") });
	// The rare site that refuses feed readers.
	if (asBrowser) tags.push({ label: t("sources.asBrowser") });
	return (
		<li className={list.row}>
			<Link
				href={routeUrl({ view: "sources", id: source.id })}
				className={list.link}
				isCurrent={isOpen}
			>
				<span className={list.title}>
					<SourceIcon kind={source.kind} src={source.icon_url} />{" "}
					<span dir="auto">{sourceName(source)}</span>
				</span>
				<span className={`${list.meta} ${list.wrapping}`}>
					{[
						fetched && t("sources.fetched", { time: fetched }),
						source.unread > 0 &&
							t("sources.unread", {
								count: source.unread.toLocaleString(locale),
							}),
					]
						.filter(Boolean)
						.join(" · ")}
					{tags.map((tag) => (
						<span
							key={tag.label}
							className={tag.isBad ? styles.bad : styles.tag}
						>
							{tag.label}
						</span>
					))}
				</span>
			</Link>
		</li>
	);
});
