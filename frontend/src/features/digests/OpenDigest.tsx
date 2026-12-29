// SPDX-License-Identifier: AGPL-3.0-only

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type RefObject, useLayoutEffect, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import type { FocusMode } from "../../app/focusMode";
import { goBack, keepScroll, keptScroll } from "../../app/router";
import { api } from "../../lib/api";
import type { Digest, MarkedRead } from "../../lib/apiTypes";
import { IS_DEMO } from "../../lib/demo";
import { plural, t } from "../../lib/i18n";
import { PHONE, useMediaQuery } from "../../lib/media";
import { useEscape } from "../../lib/shortcuts";
import { Bar } from "../../ui/Bar";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions, DialogQuestion } from "../../ui/Dialog";
import { IconButton } from "../../ui/IconButton";
import {
	CheckCheckIcon,
	EllipsisIcon,
	HeadphonesIcon,
} from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { Menu, MenuItem, MenuTrigger } from "../../ui/Menu";
import { showToast } from "../../ui/toasts";
import { patchItems } from "../list/items";
import { canListen, listenTo } from "../listen/start";
import { closePlayer, usePlaying } from "../player/player";
import { clearPosition } from "../player/position";
import { BackButton } from "../reader/BackButton";
import { BarMiddle, FocusButton, UnreadLeft } from "../reader/BarMiddle";
import reader from "../reader/Reader.module.css";
import { STATUS_KEY } from "../status/status";
import { toastFailure } from "../status/toastFailure";
import { useStatus } from "../status/useStatus";
import { useModelShown } from "../summary/SummaryCard";
import { stopWatching } from "./audio";
import { digestMeta } from "./coverage";
import { DigestAudio } from "./DigestAudio";
import styles from "./Digests.module.css";
import { DigestText } from "./DigestText";
import { DIGESTS_KEY, digestKey, HOME, scopeLabel, useDigest } from "./digests";

const backToDigests = () => goBack(HOME);

/** An open digest, its bar laid out as the article reader's (product §5,
    Bars): Back, Focus, the title area ("12 left", then the digest's
    title), Mark these N as read, Listen and ⋯. */
export function OpenDigest({
	id,
	pane,
	focus,
}: {
	id: number;
	pane: RefObject<HTMLElement | null>;
	focus: FocusMode | null;
}) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	const digest = useDigest(id);
	const playing = usePlaying();
	const isPhone = useMediaQuery(PHONE);
	const [isModelShown] = useModelShown();
	// Esc closes the digest at every width, after Focus (product §5, Layout).
	useEscape(focus?.isFocused ? null : backToDigests);
	const [isDeleting, setDeleting] = useState(false);
	// Once the pressed Mark these as read is gone, ⋯ takes the focus.
	const more = useRef<HTMLButtonElement>(null);
	const marked = (ids: readonly number[], read: boolean, isAll = read) => {
		patchItems(queryClient, ids, { read });
		// At once, so that the buttons can't be pressed again meanwhile.
		const changed = new Set(ids);
		queryClient.setQueryData<Digest>(
			digestKey(id),
			(old) =>
				old && {
					...old,
					stories: old.stories.map((row) =>
						changed.has(row.id) ? { ...row, read } : row,
					),
					...(isAll && { unread: 0 }),
				},
		);
		if (!isAll) void queryClient.invalidateQueries({ queryKey: digestKey(id) });
		void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
		void queryClient.invalidateQueries({ queryKey: DIGESTS_KEY });
	};
	const undo = useMutation({
		mutationFn: (marked: MarkedRead) =>
			api("post", "/api/items/mark-unread", { body: marked }),
		onSuccess: ({ ids }) => marked(ids, false),
		onError: (error) => toastFailure(error, t("list.markAll.undoFailed")),
	});
	const markRead = useMutation({
		// One theme's stories, or all.
		mutationFn: (theme?: number) =>
			api("post", "/api/digests/{digest_id}/mark-read", {
				path: { digest_id: id },
				query: { theme },
			}),
		onSuccess: (marking, theme) => {
			const { ids } = marking;
			marked(ids, true, theme === undefined);
			if (theme === undefined) more.current?.focus();
			if (ids.length === 0) return showToast(t("list.markAll.none"));
			showToast(plural("list.markAll.done", ids.length), {
				onUndo: () => undo.mutate(marking),
			});
		},
		onError: (error) => toastFailure(error, t("list.markAll.failed")),
	});
	const remove = useMutation({
		mutationFn: () =>
			api("delete", "/api/digests/{digest_id}", { path: { digest_id: id } }),
		onSuccess: () => {
			stopWatching(id);
			// Its audio is gone, and its position with it.
			if (playing?.kind === "digest" && playing.id === id) closePlayer();
			for (const { number } of digest.data?.episodes ?? [])
				clearPosition({ kind: "digest", id, part: number });
			queryClient.removeQueries({ queryKey: digestKey(id) });
			void queryClient.invalidateQueries({ queryKey: DIGESTS_KEY });
			void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
			showToast(t("digests.deleted"));
			goBack(HOME);
		},
		onError: (error) => toastFailure(error, t("digests.deleteFailed")),
	});

	const data = digest.data;
	// Coming back from an article opened from the digest returns to the place
	// it was scrolled to (product §8), kept when a link in it is followed.
	// The reader pane, which holds the article, scrolls it.
	// Found from the article: the pane's ref is set after this effect runs.
	const article = useRef<HTMLElement>(null);
	const hasText = !!data;
	useLayoutEffect(() => {
		if (hasText)
			article.current
				?.closest("[data-pane=reader]")
				?.scrollTo({ top: keptScroll() });
	}, [hasText]);
	const unread = data?.unread ?? 0;
	const markLabel = plural("digests.markRead", unread);
	const title = data ? scopeLabel(data) : "";
	return (
		<>
			<Bar
				label={t("reader.toolbar")}
				className={isPhone ? undefined : reader.paneToolbar}
			>
				<BackButton label={t("digests.all")} onBack={backToDigests} />
				{focus && <FocusButton focus={focus} />}
				<BarMiddle
					left={data && <UnreadLeft left={unread} view={title} />}
					title={title}
					pane={pane}
				/>
				{unread > 0 && (
					<span className={reader.group}>
						<IconButton
							label={markLabel}
							icon={<CheckCheckIcon />}
							isDisabled={IS_DEMO || markRead.isPending}
							onPress={() => markRead.mutate(undefined)}
						/>
					</span>
				)}
				{data && canListen() && (
					<span className={reader.group}>
						<IconButton
							label={t("listen.start")}
							icon={<HeadphonesIcon />}
							onPress={() =>
								listenTo({
									key: `digest-${data.id}`,
									title,
									href: `/digests/${data.id}`,
								})
							}
						/>
					</span>
				)}
				<span className={reader.toolbarEnd}>
					<MenuTrigger>
						<IconButton
							ref={more}
							label={t("reader.more")}
							icon={<EllipsisIcon />}
							isDisabled={!data}
						/>
						<Menu onAction={() => setDeleting(true)}>
							<MenuItem id="delete" isDisabled={IS_DEMO}>
								{t("digests.delete")}
							</MenuItem>
						</Menu>
					</MenuTrigger>
				</span>
			</Bar>
			{digest.isError && (
				<p role="alert" className={`${reader.content} ${reader.empty}`}>
					{digest.error.message}
				</p>
			)}
			{data && (
				<article
					ref={article}
					className={reader.article}
					aria-label={scopeLabel(data)}
					onClickCapture={(event) => {
						if (event.target instanceof Element && event.target.closest("a"))
							keepScroll(pane.current?.scrollTop ?? 0);
					}}
				>
					<h2 className={styles.title} tabIndex={-1}>
						{scopeLabel(data)}
					</h2>
					<DigestText
						digest={data}
						listen={`digest-${data.id}`}
						note={
							<>
								{digestMeta(data, timeZone, locale)}
								{isModelShown && (
									<>
										{" · "}
										<span dir="auto">{data.model}</span>
										{" · "}
										<Link href="/settings#models" className={styles.noteLink}>
											{t("summary.changeModel")}
										</Link>
									</>
								)}
							</>
						}
						audio={<DigestAudio digest={data} />}
						onMarkTheme={(theme) => markRead.mutate(theme.number)}
					/>
					{unread > 0 && (
						<div className={styles.actions}>
							<Button
								variant="primary"
								isDisabled={IS_DEMO || markRead.isPending}
								onPress={() => markRead.mutate(undefined)}
							>
								{markLabel}
							</Button>
						</div>
					)}
				</article>
			)}
			<Dialog
				title={t("digests.deleteTitle")}
				role="alertdialog"
				isOpen={isDeleting}
				onOpenChange={setDeleting}
			>
				{(close) => (
					<>
						<DialogQuestion>{t("digests.deleteText")}</DialogQuestion>
						<DialogActions>
							<Button onPress={close}>{t("digests.cancel")}</Button>
							<Button
								variant="primary"
								autoFocus
								onPress={() => {
									close();
									remove.mutate();
								}}
							>
								{t("digests.delete")}
							</Button>
						</DialogActions>
					</>
				)}
			</Dialog>
		</>
	);
}
