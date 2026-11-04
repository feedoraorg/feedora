import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useDeferredValue, useEffect, useRef } from "react";
import { ApiError, api } from "../../lib/api";
import type { Item } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { formatDate, readingMinutes } from "../../lib/time";
import { Link } from "../../ui/Link";
import { showToast } from "../../ui/toasts";
import { itemKey, patchItem } from "../list/items";
import { KindIcon } from "../sources/KindIcon";
import { useSources } from "../sources/useSources";
import { isNetworkError, STATUS_KEY } from "../status/status";
import styles from "./Reader.module.css";
import { discussion, isWebUrl, textNote } from "./reader";

export type ReaderPaneProps = {
	itemId: number | null;
	timeZone: string;
	className?: string;
};

/** The reader pane: the open article, or a hint to pick one. */
export function ReaderPane({ itemId, timeZone, className }: ReaderPaneProps) {
	// The list's selection paints first; the article renders after it, as a
	// transition, so that a long article doesn't delay the click's feedback.
	const shownId = useDeferredValue(itemId);

	return (
		<section
			// Another article starts at the top.
			key={shownId ?? "none"}
			className={className}
			aria-label={t("pane.reader")}
		>
			{shownId === null ? (
				<p className={styles.empty}>{t("reader.empty")}</p>
			) : (
				<Article id={shownId} timeZone={timeZone} />
			)}
		</section>
	);
}

function useItem(id: number) {
	return useQuery({
		queryKey: itemKey(id),
		queryFn: ({ signal }) =>
			api("get", "/api/items/{item_id}", { signal, path: { item_id: id } }),
		// An article that doesn't exist won't appear by asking again.
		retry: (failures, error) =>
			error instanceof ApiError && error.status >= 500 && failures < 3,
		refetchOnWindowFocus: false,
	});
}

/** Marks the article read once it is open, at once in every list. */
function useMarkReadOnOpen(item: Item | undefined) {
	const queryClient = useQueryClient();
	const { mutate } = useMutation({
		mutationFn: (id: number) =>
			api("put", "/api/items/{item_id}/state", {
				path: { item_id: id },
				body: { read: true, read_via: "open" },
			}),
		onMutate: (id) => patchItem(queryClient, id, { read: true }),
		onError: (error, id) => {
			patchItem(queryClient, id, { read: false });
			// A lost connection shows its banner instead.
			if (!isNetworkError(error)) showToast(t("reader.markReadFailed"));
		},
		onSuccess: () => queryClient.invalidateQueries({ queryKey: STATUS_KEY }),
	});
	const marked = useRef(false);
	useEffect(() => {
		if (!item || item.read || marked.current) return;
		marked.current = true;
		mutate(item.id);
	}, [item, mutate]);
}

function Article({ id, timeZone }: { id: number; timeZone: string }) {
	const query = useItem(id);
	const item = query.data;
	useMarkReadOnOpen(item);
	const sources = useSources().data;

	if (!item) {
		// A lost connection shows its banner and loads the article once back.
		return query.isError && !isNetworkError(query.error) ? (
			<p role="alert" className={styles.empty}>
				{query.error.message}
			</p>
		) : null;
	}
	const [first, ...others] = item.sources;
	const kind = sources?.find((source) => source.id === first?.id)?.kind;
	const thread = discussion(item);
	const note = textNote(item);
	const lang = item.lang ?? undefined;
	return (
		<article className={styles.article}>
			<header>
				{first && (
					<p className={styles.sources}>
						{kind && <KindIcon kind={kind} />}
						<strong dir="auto">{first.title}</strong>
						{others.length > 0 && (
							<span>
								{t("reader.alsoOn", {
									sources: others.map((source) => source.title).join(", "),
								})}
							</span>
						)}
					</p>
				)}
				<h2 className={styles.title} lang={lang} dir="auto">
					{item.title}
				</h2>
				<p className={styles.meta}>
					<time dateTime={item.published_at ?? item.first_seen_at}>
						{formatDate(
							item.published_at ?? item.first_seen_at,
							timeZone,
							document.documentElement.lang,
						)}
					</time>
					{item.word_count > 0 && (
						<span>
							{t("reader.minutes", {
								count: readingMinutes(item.word_count),
							})}
						</span>
					)}
					{thread && (
						<Link href={thread.url} isExternal className={styles.link}>
							{t("reader.discussion", { source: thread.source })}
						</Link>
					)}
				</p>
			</header>
			{note && (
				<p className={styles.note}>
					{t(`reader.note.${note}`)}
					{isWebUrl(item.url) && (
						<>
							{" · "}
							<Link href={item.url} isExternal className={styles.link}>
								{t("reader.openOriginal")}
							</Link>
						</>
					)}
				</p>
			)}
		</article>
	);
}
