// SPDX-License-Identifier: AGPL-3.0-only

import {
	type Mutation,
	type QueryClient,
	useQueryClient,
} from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import type { ListView } from "../../app/boot";
import { isMarkView } from "../../app/boot";
import { onRequestError } from "../../app/queryClient";
import { ApiError, api } from "../../lib/api";
import type { PickingChange, Picks } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { useEscape, useShortcut } from "../../lib/shortcuts";
import { timeAgo } from "../../lib/time";
import { Button } from "../../ui/Button";
import { Notice } from "../../ui/Card";
import { Checkbox } from "../../ui/Checkbox";
import { AlertIcon } from "../../ui/icons/icons";
import { SearchField } from "../../ui/SearchField";
import { type OptionGroup, Select } from "../../ui/Select";
import { useListChoice } from "../list/filter";
import { useItems } from "../list/ItemList";
import { patchItems } from "../list/items";
import { ListChoices } from "../list/ListPane";
import { useChangeState } from "../list/state";
import { useLoadAhead } from "../list/useLoadAhead";
import { isSearchable, MAX_QUERY, NO_FILTERS } from "../search/search";
import { useSearchResults } from "../search/useSearchResults";
import { useSourceName, useSources } from "../sources/useSources";
import { STATUS_KEY } from "../status/status";
import { toastFailure } from "../status/toastFailure";
import { useStatus } from "../status/useStatus";
import { streamChoiceLabel } from "./digests";
import styles from "./Picking.module.css";

export type PickingViewProps = {
	header: (controls?: ReactNode) => ReactNode;
	/** The saved searches, topics and sources, as New digest's From has them. */
	groups: readonly OptionGroup<string>[];
	onDone: () => void;
	/** After Cancel has put the picks back. */
	onCancel: () => void;
};

/** Pick articles… (product §8): any list, or what a search finds, a checkbox
    on each row; a tick picks the article at once, so ticks stay while the
    list changes. Cancel,
    Esc and Back put the picks back as they were when it opened. */
export function PickingView({
	header,
	groups,
	onDone,
	onCancel,
}: PickingViewProps) {
	const [key, setKey] = useState("stream");
	const view = viewOf(key);
	const choice = useListChoice(view);
	const listed = useItems(view, choice);
	// Words in the box show what search finds instead, most relevant first.
	const [q, setQ] = useState("");
	const isSearching = isSearchable(q);
	const { results } = useSearchResults(q, NO_FILTERS);
	const query = isSearching ? results : listed;
	const { data, hasNextPage, isFetching, fetchNextPage } = query;
	const status = useStatus().data;
	const picks = status?.picked ?? 0;
	const timeZone = status?.time_zone ?? "UTC";
	const { locale } = useLocale();
	const nameOf = useSourceName();
	const sources = useSources();
	const changeState = useChangeState();
	const queryClient = useQueryClient();
	// The picks as they were, with their times, and the articles ticked or
	// unticked since, as left and as they were: Cancel's to put back.
	const [found, setFound] = useState<Picks | null>(null);
	const ticked = useRef(new Map<number, PickingChange>());
	// Why the picks couldn't be loaded, until Try again asks once more.
	const [loadError, setLoadError] = useState<string | null>(null);
	useEffect(() => {
		if (found || loadError !== null) return;
		let isGone = false;
		api("get", "/api/picks").then(
			(picks) => isGone || setFound(picks),
			(error) => {
				if (isGone) return;
				onRequestError(error);
				setLoadError(
					error instanceof ApiError ? error.message : t("error.unknown"),
				);
			},
		);
		return () => {
			isGone = true;
		};
	}, [found, loadError]);
	const [isCancelling, setCancelling] = useState(false);
	// Left by Done or Cancel: anything else, such as Back, cancels.
	const isLeft = useRef(false);
	const putBack = async () => {
		// After the ticks still on their way, which would pick again.
		await ticksSent(queryClient);
		const { ids } = await api("post", "/api/picks/undo", {
			body: { changes: [...ticked.current.values()] },
		});
		const picked = new Set(ids);
		const changed = [...ticked.current.keys()];
		patchItems(
			queryClient,
			changed.filter((id) => picked.has(id)),
			{ picked: true },
		);
		patchItems(
			queryClient,
			changed.filter((id) => !picked.has(id)),
			{ picked: false },
		);
		void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
	};
	const cancel = async () => {
		if (isCancelling) return;
		// Nothing to put back.
		if (ticked.current.size === 0) {
			isLeft.current = true;
			onCancel();
			return;
		}
		setCancelling(true);
		try {
			await putBack();
			isLeft.current = true;
			onCancel();
		} catch (error) {
			setCancelling(false);
			onRequestError(error);
			toastFailure(error, t("item.changeFailed"));
		}
	};
	const done = () => {
		isLeft.current = true;
		onDone();
	};
	// Back, or another view opened: Cancel, once the view is gone.
	const leaving = useRef(() => {});
	leaving.current = () => {
		if (isLeft.current || ticked.current.size === 0) return;
		putBack().catch((error) => {
			onRequestError(error);
			toastFailure(error, t("item.changeFailed"));
		});
	};
	useEffect(() => () => leaving.current(), []);
	const tick = (id: number, picked: boolean) => {
		const before = ticked.current.get(id);
		// Its first tick here says what it was; picked since the view opened,
		// it has no time known here.
		const at = found?.picks.find((pick) => pick.id === id)?.picked_at;
		ticked.current.set(id, {
			id,
			picked,
			picked_at: before
				? before.picked_at
				: picked
					? null
					: (at ?? new Date().toISOString()),
		});
		changeState(id, { picked });
	};
	const list = useRef<HTMLOListElement>(null);
	const end = useRef<HTMLDivElement>(null);
	const pane = useRef<HTMLDivElement>(null);
	const toTop = () => pane.current?.closest("main")?.scrollTo({ top: 0 });
	const [now] = useState(Date.now);
	// Not while Cancel puts the picks back: it leaves itself.
	useEscape(isCancelling ? null : () => void cancel());
	// The page's title has the focus, as on any page: New digest is gone.
	useEffect(() => {
		document.querySelector<HTMLElement>("main h1")?.focus();
	}, []);

	const canLoadMore = hasNextPage && !query.isFetchNextPageError && !isFetching;
	useLoadAhead(end, canLoadMore, fetchNextPage);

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
				<div className={styles.actions}>
					<Button isDisabled={isCancelling} onPress={cancel}>
						{t("pick.cancel")}
					</Button>
					<Button variant="primary" isDisabled={isCancelling} onPress={done}>
						{plural("pick.done", picks)}
					</Button>
				</div>,
			)}
			<div ref={pane} className={styles.picking}>
				<SearchField
					label={t("pick.searchLabel")}
					placeholder={t("search.placeholder")}
					value={q}
					maxLength={MAX_QUERY}
					onChange={(next) => {
						toTop();
						setQ(next);
					}}
				/>
				{/* A search looks through every article: the list's choices
				    wait until the box is cleared. */}
				{!isSearching && (
					<div className={styles.choices}>
						<Select
							label={t("digests.from")}
							groups={[
								{
									id: "first",
									label: "",
									options: [
										{ id: "stream", label: streamChoiceLabel(sources.data) },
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
				)}
				{loadError !== null && (
					<Notice
						role="alert"
						icon={<AlertIcon />}
						action={
							<Button onPress={() => setLoadError(null)}>
								{t("list.retry")}
							</Button>
						}
					>
						{loadError}
					</Notice>
				)}
				{data && items.length === 0 && !hasNextPage ? (
					<p className={styles.empty}>
						{t(isSearching ? "search.none" : "list.noArticles")}
					</p>
				) : (
					<ol ref={list} className={styles.rows}>
						{items.map((item) => (
							<li key={item.id} className={styles.row}>
								<Checkbox
									aria-label={item.title}
									isSelected={item.picked}
									// Once the picks as they were are known, until Cancel.
									isDisabled={!found || isCancelling}
									// A PUT each, rolled back on failure (useChangeState).
									onChange={(picked) => tick(item.id, picked)}
								>
									<span className={styles.title} dir="auto">
										{item.title}
									</span>
									<span className={styles.meta}>
										{item.sources[0] && (
											<span dir="auto">{nameOf(item.sources[0])}</span>
										)}
										<time dateTime={item.listed_at}>
											{timeAgo(item.listed_at, now, timeZone, locale)}
										</time>
									</span>
								</Checkbox>
							</li>
						))}
					</ol>
				)}
				<div ref={end}>
					{query.isFetchNextPageError && !isFetching && (
						<Button onPress={() => void fetchNextPage()}>
							{t("list.retry")}
						</Button>
					)}
				</div>
			</div>
		</>
	);
}

function viewOf(key: string): ListView {
	if (key === "today" || key === "starred" || key === "picked")
		return { view: key };
	const [view, id] = key.split(":");
	return view === "source" ||
		view === "saved" ||
		view === "topic" ||
		view === "category"
		? { view, id: Number(id) }
		: { view: "stream" };
}

/** Resolves once every article state change sent has had its answer. */
function ticksSent(queryClient: QueryClient): Promise<void> {
	const filters = {
		predicate: (mutation: Mutation<unknown, unknown, unknown, unknown>) =>
			mutation.options.scope?.id === "item-state",
	};
	return new Promise((resolve) => {
		if (queryClient.isMutating(filters) === 0) return resolve();
		const stop = queryClient.getMutationCache().subscribe(() => {
			if (queryClient.isMutating(filters) > 0) return;
			stop();
			resolve();
		});
	});
}
