import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef } from "react";
import { type ListRoute, routeUrl } from "../../app/router";
import { api } from "../../lib/api";
import type { Source, StoryMember } from "../../lib/apiTypes";
import { listOf, t } from "../../lib/i18n";
import { IconButton } from "../../ui/IconButton";
import { UnlinkIcon } from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { showToast } from "../../ui/toasts";
import { itemKey, patchItem } from "../list/items";
import { SourceIcon } from "../sources/SourceIcon";
import { isNetworkError, STATUS_KEY } from "../status/status";
import styles from "./Reader.module.css";

/** The other articles of the open article's story, the most similar first,
    each with its site's icon. Each opens in the reader and can be unlinked
    from the story. */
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
			if (!isNetworkError(error)) showToast(t("reader.story.unlinkFailed"));
		},
	});
	if (members.length === 0) return null;

	return (
		<section
			aria-labelledby={heading}
			className={`${styles.note} ${styles.story}`}
		>
			<h3
				id={heading}
				ref={headingRef}
				tabIndex={-1}
				className={styles.storyHeading}
			>
				{t("reader.story.title")}
			</h3>
			<ul className={styles.storyList}>
				{members.map((member) => {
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
								isDisabled={unlink.isPending}
								onPress={() => unlink.mutate(member.id)}
							/>
						</li>
					);
				})}
			</ul>
		</section>
	);
}
