import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef } from "react";
import { type ListRoute, routeUrl } from "../../app/router";
import { api } from "../../lib/api";
import type { StoryMember } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { IconButton } from "../../ui/IconButton";
import { UnlinkIcon } from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { showToast } from "../../ui/toasts";
import { itemKey, patchItem } from "../list/items";
import { isNetworkError, STATUS_KEY } from "../status/status";
import styles from "./Reader.module.css";

/** The open article's story as a two-level tree: its lead, then the articles
    that joined it. Each other article opens in the reader and can be
    unlinked from the story. */
export function StoryList({
	itemId,
	members,
	route,
	nameOf,
	onAlone,
}: {
	itemId: number;
	members: StoryMember[];
	route: ListRoute;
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
			if (members.length > 2) headingRef.current?.focus();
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
	const [lead, ...joined] = members;
	if (!lead) return null;
	const sources = new Set(
		members.flatMap((member) => member.sources.map((source) => source.id)),
	).size;

	function node(member: StoryMember) {
		return (
			<div
				className={styles.storyNode}
				data-current={member.current || undefined}
			>
				<span className={styles.storySources} dir="auto">
					{member.sources.map(nameOf).join(", ")}
				</span>
				{member.current ? (
					<span className={styles.storyCurrent}>
						{t("reader.story.current")}
					</span>
				) : (
					<>
						<Link
							href={routeUrl({ ...route, itemId: member.id })}
							className={`${styles.storyLink} ${member.read ? styles.storyRead : ""}`}
						>
							<span dir="auto" title={member.title}>
								{member.title}
							</span>
						</Link>
						<IconButton
							label={t("reader.story.unlinkLabel", { title: member.title })}
							icon={<UnlinkIcon />}
							isDisabled={unlink.isPending}
							onPress={() => unlink.mutate(member.id)}
						/>
					</>
				)}
			</div>
		);
	}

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
				{plural("reader.story.title", sources)}
			</h3>
			<ul className={styles.storyTree}>
				<li>
					{node(lead)}
					<ul className={styles.storyJoined}>
						{joined.map((member) => (
							<li key={member.id} className={styles.storyBranch}>
								{node(member)}
							</li>
						))}
					</ul>
				</li>
			</ul>
		</section>
	);
}
