import { type ReactNode, useEffect, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import type { ListView } from "../../app/boot";
import { isMarkView } from "../../app/boot";
import { useEscape } from "../../app/listLayout";
import { plural, t } from "../../lib/i18n";
import { useShortcut } from "../../lib/shortcuts";
import { articleTime, timeAgo } from "../../lib/time";
import { Button } from "../../ui/Button";
import { Checkbox } from "../../ui/Checkbox";
import { type OptionGroup, Select } from "../../ui/Select";
import { useListChoice } from "../list/filter";
import { useItems } from "../list/ItemList";
import { ListChoices } from "../list/ListPane";
import { useChangeState } from "../list/state";
import { useSourceName } from "../sources/useSources";
import { useStatus } from "../status/useStatus";
import styles from "./Picking.module.css";

export type PickingViewProps = {
	header: (controls?: ReactNode) => ReactNode;
	/** The saved searches, topics and sources, as New digest's From has them. */
	groups: readonly OptionGroup<string>[];
	onDone: () => void;
};

/** Pick articles… (product §8): any list, a checkbox on each row; a tick
    picks the article at once, so ticks stay while the list changes. */
export function PickingView({ header, groups, onDone }: PickingViewProps) {
	const [key, setKey] = useState("stream");
	const view = viewOf(key);
	const choice = useListChoice(view);
	const query = useItems(view, choice);
	const { data, hasNextPage, isFetching, fetchNextPage } = query;
	const status = useStatus().data;
	const picks = status?.picked ?? 0;
	const timeZone = status?.time_zone ?? "UTC";
	const { locale } = useLocale();
	const nameOf = useSourceName();
	const changeState = useChangeState();
	const list = useRef<HTMLOListElement>(null);
	const end = useRef<HTMLDivElement>(null);
	const pane = useRef<HTMLDivElement>(null);
	const toTop = () => pane.current?.closest("main")?.scrollTo({ top: 0 });
	const [now] = useState(Date.now);
	useEscape(onDone);
	// The page's title has the focus, as on any page: New digest is gone.
	useEffect(() => {
		document.querySelector<HTMLElement>("main h1")?.focus();
	}, []);

	const canLoadMore = hasNextPage && !query.isFetchNextPageError && !isFetching;
	useEffect(() => {
		const target = end.current;
		if (!target || !canLoadMore) return;
		const observer = new IntersectionObserver(
			([entry]) => {
				if (entry?.isIntersecting) void fetchNextPage();
			},
			{
				root: pane.current?.closest("main"),
				rootMargin: "0px 0px 200% 0px",
			},
		);
		observer.observe(target);
		return () => observer.disconnect();
	}, [canLoadMore, fetchNextPage]);

	// j and k move the focus from row to row, x ticks the focused one.
	const boxes = () => [
		...(list.current?.querySelectorAll<HTMLInputElement>("input") ?? []),
	];
	const move = (step: 1 | -1) => {
		const all = boxes();
		const at = all.indexOf(document.activeElement as HTMLInputElement);
		const next =
			at === -1
				? all[0]
				: all[Math.min(all.length - 1, Math.max(0, at + step))];
		next?.focus();
		next?.closest("li")?.scrollIntoView({ block: "nearest" });
	};
	useShortcut("next", () => move(1));
	useShortcut("previous", () => move(-1));
	useShortcut("tick", () => {
		const focused = boxes().find((box) => box === document.activeElement);
		if (!focused) return false;
		focused.click();
	});

	const items = data?.pages.flatMap((page) => page.items) ?? [];
	return (
		<>
			{header(
				<Button variant="primary" onPress={onDone}>
					{plural("pick.done", picks)}
				</Button>,
			)}
			<div ref={pane} className={styles.picking}>
				<div className={styles.choices}>
					<Select
						label={t("digests.from")}
						groups={[
							{
								id: "first",
								label: "",
								options: [
									{ id: "stream", label: t("digests.stream") },
									{ id: "today", label: t("view.today") },
									{ id: "starred", label: t("view.starred") },
									{ id: "picked", label: t("view.picked") },
								],
							},
							...groups.filter((g) => g.options.length > 0),
						]}
						value={key}
						onChange={(next) => {
							toTop();
							setKey(next);
						}}
					/>
					{/* Starred and Picked have no choices, as their lists. */}
					{!isMarkView(view) && (
						<div className={styles.listChoices}>
							<ListChoices view={view} onChange={toTop} />
						</div>
					)}
				</div>
				{data && items.length === 0 && !hasNextPage ? (
					<p className={styles.empty}>{t("list.noArticles")}</p>
				) : (
					<ol ref={list} className={styles.rows}>
						{items.map((item) => (
							<li key={item.id} className={styles.row}>
								<Checkbox
									aria-label={item.title}
									isSelected={item.picked}
									// A PUT each, rolled back on failure (useChangeState).
									onChange={(picked) => changeState(item.id, { picked })}
								>
									<span className={styles.title} dir="auto">
										{item.title}
									</span>
									<span className={styles.meta}>
										{item.sources[0] && (
											<span dir="auto">{nameOf(item.sources[0])}</span>
										)}
										<time dateTime={articleTime(item)}>
											{timeAgo(articleTime(item), now, timeZone, locale)}
										</time>
									</span>
								</Checkbox>
							</li>
						))}
					</ol>
				)}
				<div ref={end} />
			</div>
		</>
	);
}

function viewOf(key: string): ListView {
	if (key === "today" || key === "starred" || key === "picked")
		return { view: key };
	const [view, id] = key.split(":");
	return view === "source" || view === "saved" || view === "topic"
		? { view, id: Number(id) }
		: { view: "stream" };
}
