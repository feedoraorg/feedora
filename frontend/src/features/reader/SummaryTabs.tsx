// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery } from "@tanstack/react-query";
import { type Ref, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import { ApiError, api } from "../../lib/api";
import type { Item } from "../../lib/apiTypes";
import { IS_DEMO } from "../../lib/demo";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Card } from "../../ui/Card";
import { SparklesIcon } from "../../ui/icons/icons";
import { type TabItem, Tabs } from "../../ui/Tabs";
import type { ListenTarget } from "../listen/start";
import { useStatusData } from "../status/useStatus";
import {
	SetupLinks,
	SummaryActions,
	SummaryPanel,
} from "../summary/SummaryCard";
import { sizeLabel, summarySizeKey } from "../summary/summary";
import type { useSummarize } from "../summary/useSummarize";
import styles from "./Reader.module.css";

export type SummaryTab = "summary" | "discussion";

/** The tab chosen on this article: null, its first one, until then. */
export function useSummaryTab() {
	const [picked, pick] = useState<SummaryTab | null>(null);
	return { picked, pick };
}

type Summarize = ReturnType<typeof useSummarize>;

/** The article's summaries as tabs above its text (product §5), the
    Summary card's header row (App cards): Article, and Discussion for
    every site's comments, one short word each so that both and the
    actions fit one line on a phone. A written summary shows whole, with
    its Listen and Regenerate at the row's end; a tab with nothing yet
    offers Summarize on its own row, under the article's estimate.
    An article opens on its first tab, whichever was chosen on another.
    Selecting a tab never calls a model. */
export function SummaryTabs({
	item,
	summarize,
	discussionSummary,
	tab,
	onSummarize,
	onSummarizeDiscussion,
	section,
	listen,
	lang,
	timeZone,
}: {
	item: Item;
	summarize: Summarize;
	discussionSummary: Summarize;
	tab: ReturnType<typeof useSummaryTab>;
	/** Writes the article's summary; undefined without text. */
	onSummarize: (() => void) | undefined;
	onSummarizeDiscussion: (() => void) | undefined;
	/** The tabs, which Summarize scrolls to. */
	section: Ref<HTMLElement>;
	listen: ListenTarget | null;
	lang: string | undefined;
	timeZone: string;
}) {
	const row = useRef<HTMLDivElement>(null);
	const focusTabs = () =>
		row.current
			?.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]')
			?.focus();
	const has = {
		summary: !!(item.summary || summarize.run || summarize.asking),
		discussion: !!(
			item.discussion_summary ||
			discussionSummary.run ||
			discussionSummary.asking
		),
	};
	// Without a text model, nothing to show and nothing to write: Summarize
	// still brings the tabs, with the way to set one up.
	const isWithoutModel = useStatusData()?.topic_suggestions === null;
	if (isWithoutModel && !has.summary && !has.discussion) return null;
	const tabs: TabItem<SummaryTab>[] = [];
	if (has.summary || onSummarize) {
		tabs.push({
			id: "summary",
			label: t("summary.tab.article"),
			icon: <SparklesIcon />,
		});
	}
	if (item.has_discussion || has.discussion) {
		tabs.push({
			id: "discussion",
			label: t("summary.tab.discussion"),
			icon: <SparklesIcon />,
		});
	}
	const [first] = tabs;
	if (!first) return null;
	const selected = tabs.find(({ id }) => id === tab.picked)?.id ?? first.id;
	const site =
		item.sources.find((source) => source.comments_site)?.comments_site ??
		undefined;
	const shown = selected === "summary" ? summarize : discussionSummary;
	const stored =
		selected === "summary" ? item.summary : item.discussion_summary;
	return (
		<section
			ref={section}
			aria-label={t("summary.tabs")}
			className={styles.summaries}
		>
			<Card ai={has[selected]}>
				<div ref={row}>
					<Tabs
						label={t("summary.tabs")}
						tabs={tabs}
						selected={selected}
						onChange={tab.pick}
						actions={
							stored && (
								<SummaryActions
									kind={selected === "summary" ? "article" : "discussion"}
									listen={listen}
									isWriting={shown.run?.status === "streaming"}
									onRegenerate={shown.start}
								/>
							)
						}
					>
						{selected === "summary" ? (
							has.summary ? (
								<SummaryPanel
									kind="article"
									url={item.url}
									part={{
										summary: item.summary,
										run: summarize.run,
										isReserved: summarize.hasStarted,
										onRegenerate: summarize.start,
										asking: summarize.asking,
										onConfirm: summarize.confirm,
										onCancel: summarize.cancel,
									}}
									listen={listen}
									lang={lang}
									timeZone={timeZone}
									focusTabs={focusTabs}
								/>
							) : (
								<ArticleLine itemId={item.id} onSummarize={onSummarize} />
							)
						) : has.discussion ? (
							<SummaryPanel
								kind="discussion"
								url={item.url}
								part={{
									summary: item.discussion_summary,
									run: discussionSummary.run,
									isReserved: discussionSummary.hasStarted,
									onRegenerate: discussionSummary.start,
									asking: discussionSummary.asking,
									onConfirm: discussionSummary.confirm,
									onCancel: discussionSummary.cancel,
								}}
								site={site}
								listen={listen}
								lang={lang}
								timeZone={timeZone}
								focusTabs={focusTabs}
							/>
						) : (
							<p className={styles.unwritten}>
								<span>{t("summary.discussionNone")}</span>
								<Button isDisabled={IS_DEMO} onPress={onSummarizeDiscussion}>
									{t("reader.summarize")}
								</Button>
							</p>
						)}
					</Tabs>
				</div>
			</Card>
		</section>
	);
}

/** The Summary tab before a summary: what it would cost, asked of the
    server, which calls no model for it, then Summarize. */
function ArticleLine({
	itemId,
	onSummarize,
}: {
	itemId: number;
	onSummarize: (() => void) | undefined;
}) {
	const { locale } = useLocale();
	const size = useQuery({
		queryKey: summarySizeKey(itemId),
		queryFn: ({ signal }) =>
			api("get", "/api/items/{item_id}/summary/size", {
				path: { item_id: itemId },
				signal,
			}),
		retry: false,
	});
	const code = size.error instanceof ApiError ? size.error.code : null;
	if (code === "ai_not_configured") {
		return (
			<p className={styles.unwritten}>
				<span>
					{t("summary.notConfigured")}
					<SetupLinks code={code} />
				</span>
			</p>
		);
	}
	return (
		<p className={styles.unwritten}>
			<span>
				{size.data
					? t("summary.none", { size: sizeLabel(size.data, locale) })
					: t("summary.noneYet")}
			</span>
			<Button isDisabled={IS_DEMO} onPress={onSummarize}>
				{t("reader.summarize")}
			</Button>
		</p>
	);
}
