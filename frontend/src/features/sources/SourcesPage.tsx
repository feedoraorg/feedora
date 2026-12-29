// SPDX-License-Identifier: AGPL-3.0-only

import { type ReactNode, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import { useBackFocus } from "../../app/backFocus";
import { type ReaderPhase, useKept } from "../../app/readerPhase";
import { openView, routeUrl } from "../../app/router";
import type { Category, Source, SourceFetches } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { ShortcutsOff } from "../../lib/shortcuts";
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

function SourceList({
	header,
	backToTop,
	className,
	openId,
}: Pick<SourcesPageProps, "header" | "backToTop" | "className" | "openId">) {
	const sources = useSources().data;
	const categories = useCategories().data;
	const fetches = useSystem().data?.sources;
	const { locale } = useLocale();
	const [query, setQuery] = useState("");
	const [show, setShow] = useState<Show>("all");
	const now = Date.now();
	const pane = useRef<HTMLElement>(null);
	useBackFocus(openId, pane, (id) => `a[href="/sources/${id}"]`);
	const states = new Map(
		sources?.map((source) => [source.id, sourceState(source, now)]),
	);
	const isShown = (source: Source, kind: Show) =>
		kind === "all" ||
		(kind === "problems"
			? isUnfetched(states.get(source.id) ?? null)
			: source.status === "paused");
	const count = (kind: Show) =>
		sources?.filter((source) => isShown(source, kind)).length ?? 0;
	const words = query.trim().toLocaleLowerCase(locale);
	const matching =
		sources?.filter(
			(source) =>
				isShown(source, show) &&
				(sourceName(source).toLocaleLowerCase(locale).includes(words) ||
					source.url.toLocaleLowerCase(locale).includes(words)),
		) ?? [];
	const byId = new Map(fetches?.map((fetch) => [fetch.id, fetch]));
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
			{sources && sources.length > 0 && matching.length === 0 && (
				<p className={list.empty}>{t("sources.none")}</p>
			)}
			{groups(matching, categories).map(([name, members]) => (
				<section key={name} className={styles.group} aria-label={name}>
					<h2 className={styles.heading}>{name}</h2>
					<ul className={list.items}>
						{members.map((source) => (
							<SourceRow
								key={source.id}
								source={source}
								state={states.get(source.id) ?? null}
								fetch={byId.get(source.id)}
								isOpen={source.id === openId}
								when={(iso) => ago(iso, now, locale)}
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
				</div>
			)}
			{backToTop}
		</section>
	);
}

/** The sources by category, A-Z, then those without one, then Saved
    pages. */
function groups(
	sources: Source[],
	categories: Category[] | undefined,
): [string, Source[]][] {
	const named = [...(categories ?? [])].sort((a, b) =>
		a.name.localeCompare(b.name),
	);
	const result: [string, Source[]][] = named.map((category) => [
		category.name,
		sources.filter(
			(source) => source.category_id === category.id && source.kind !== "pages",
		),
	]);
	const known = new Set(named.map((category) => category.id));
	result.push([
		t("sources.noCategory"),
		sources.filter(
			(source) =>
				source.kind !== "pages" &&
				(source.category_id === null || !known.has(source.category_id)),
		),
	]);
	result.push([
		t("kind.pages"),
		sources.filter((source) => source.kind === "pages"),
	]);
	return result.filter(([, members]) => members.length > 0);
}

/** How long ago `iso` was, as a sentence says it: "8 min. ago", "now". */
function ago(iso: string, now: number, locale: string): string {
	const minutes = Math.max(0, (now - new Date(iso).getTime()) / 60_000);
	const [value, unit] =
		minutes < 1
			? ([0, "second"] as const)
			: minutes < 60
				? ([minutes, "minute"] as const)
				: minutes < 24 * 60
					? ([minutes / 60, "hour"] as const)
					: ([minutes / (24 * 60), "day"] as const);
	return new Intl.RelativeTimeFormat(locale, {
		numeric: value === 0 ? "auto" : "always",
		style: "short",
	}).format(-Math.floor(value), unit);
}

function SourceRow({
	source,
	state,
	fetch,
	isOpen,
	when,
}: {
	source: Source;
	state: SourceState | null;
	fetch: SourceFetches | undefined;
	isOpen: boolean;
	when: (iso: string) => string;
}) {
	// What needs a look stands out.
	const tags: { label: string; isBad?: boolean }[] = [];
	if (state)
		tags.push({ label: t(`source.${state}`), isBad: isUnfetched(state) });
	if (!source.in_stream) tags.push({ label: t("source.notInStream") });
	if (source.auto_summaries) tags.push({ label: t("source.autoSummary") });
	// The rare site that refuses feed readers.
	if (fetch?.as_browser) tags.push({ label: t("sources.asBrowser") });
	// Saved pages is never fetched.
	const fetched =
		source.kind !== "pages" && fetch?.last_fetch_at
			? t("sources.fetched", { time: when(fetch.last_fetch_at) })
			: null;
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
					{[fetched, source.unread > 0 && plural("list.new", source.unread)]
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
}
