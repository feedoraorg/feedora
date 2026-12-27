// SPDX-License-Identifier: AGPL-3.0-only

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useLayoutEffect, useRef, useState } from "react";
import { type ListRoute, routeUrl } from "../../app/router";
import { api } from "../../lib/api";
import type { Source, StoryMember } from "../../lib/apiTypes";
import { IS_DEMO } from "../../lib/demo";
import { listOf, plural, t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Card, CardHeader, CardRow } from "../../ui/Card";
import { IconButton } from "../../ui/IconButton";
import { LayersIcon, UnlinkIcon } from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { showToast } from "../../ui/toasts";
import { itemKey, patchItem } from "../list/items";
import { SourceIcon } from "../sources/SourceIcon";
import { STATUS_KEY } from "../status/status";
import { toastFailure } from "../status/toastFailure";
import styles from "./Reader.module.css";

/** The story articles shown before Show N more. */
const FIRST_MEMBERS = 3;

/** Also covered by, a card (product §5, App cards): the other articles of
    the open article's story, the most similar first, one row each with its
    site's icon: the first 3, then Show N more for the rest.
    Each opens in the reader and can be unlinked from the story. */
export function StoryList({
	itemId,
	members,
	route,
	sources,
	nameOf,
	onAlone,
}: {
	itemId: number;
	members: StoryMember[];
	route: ListRoute;
	/** Every source, for the icons; undefined while they load. */
	sources: Source[] | undefined;
	nameOf: (source: { id: number; title: string }) => string;
	/** Called once an unlink leaves the article alone: the section goes away,
	    so the caller takes the focus. */
	onAlone: () => void;
}) {
	const heading = useId();
	const headingRef = useRef<HTMLHeadingElement>(null);
	const listRef = useRef<HTMLUListElement>(null);
	const [isAll, setAll] = useState(false);
	// Show N more moves the focus to the first article it shows.
	const focusFirstNew = useRef(false);
	useLayoutEffect(() => {
		if (!isAll || !focusFirstNew.current) return;
		focusFirstNew.current = false;
		listRef.current?.children[FIRST_MEMBERS]?.querySelector("a")?.focus();
	}, [isAll]);
	const queryClient = useQueryClient();
	const unlink = useMutation({
		mutationFn: (memberId: number) =>
			api("post", "/api/items/{item_id}/not-same-story", {
				path: { item_id: memberId },
			}),
		onSuccess: async ({ read }, memberId) => {
			// Unread again when it was read only through the story; the lists
			// keep their rows until the next refresh.
			patchItem(queryClient, memberId, { read });
			showToast(t("reader.story.unlinkDone"));
			// The pressed button goes away: the focus stays in the section, or
			// goes to the caller when the section goes too.
			if (members.length > 1) headingRef.current?.focus();
			else onAlone();
			await Promise.all(
				// This story and the unlinked article's own, and the counts.
				[itemKey(itemId), itemKey(memberId), STATUS_KEY].map((queryKey) =>
					queryClient.invalidateQueries({ queryKey }),
				),
			);
		},
		onError: (error) => {
			// The pressed button was disabled meanwhile, which drops its focus.
			headingRef.current?.focus();
			toastFailure(error, t("reader.story.unlinkFailed"));
		},
	});
	if (members.length === 0) return null;
	const hidden = isAll ? 0 : Math.max(0, members.length - FIRST_MEMBERS);
	const shown = hidden > 0 ? members.slice(0, FIRST_MEMBERS) : members;

	return (
		<Card as="section" aria-labelledby={heading}>
			<CardHeader
				icon={<LayersIcon />}
				title={
					<h3
						id={heading}
						ref={headingRef}
						tabIndex={-1}
						className={styles.storyHeading}
					>
						{t("reader.story.title")}
					</h3>
				}
			/>
			<ul ref={listRef} className={styles.storyList}>
				{shown.map((member) => {
					const [first] = member.sources;
					const source = sources?.find((s) => s.id === first?.id);
					const names = listOf(member.sources.map(nameOf));
					return (
						<li key={member.id} className={styles.storyNode}>
							<span className={styles.storyIcon} title={names}>
								<SourceIcon
									kind={source?.kind ?? "rss"}
									src={source?.icon_url ?? null}
								/>
							</span>
							<Link
								href={routeUrl({ ...route, itemId: member.id })}
								label={t("reader.story.link", {
									sources: names,
									title: member.title,
								})}
								className={`${styles.storyLink} ${member.read ? styles.storyRead : ""}`}
							>
								<span dir="auto" title={member.title}>
									{member.title}
								</span>
							</Link>
							<IconButton
								label={t("reader.story.unlinkLabel", { title: member.title })}
								tooltip={t("reader.story.unlink")}
								icon={<UnlinkIcon />}
								isDisabled={IS_DEMO || unlink.isPending}
								onPress={() => unlink.mutate(member.id)}
							/>
						</li>
					);
				})}
			</ul>
			{hidden > 0 && (
				<CardRow>
					<Button
						variant="link"
						onPress={() => {
							focusFirstNew.current = true;
							setAll(true);
						}}
					>
						{plural("reader.story.more", hidden)}
					</Button>
				</CardRow>
			)}
		</Card>
	);
}
