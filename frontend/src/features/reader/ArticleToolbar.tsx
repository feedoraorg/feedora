import type { Key } from "react-aria-components";
import type { Item } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { IconButton, IconLink, IconToggle } from "../../ui/IconButton";
import {
	EllipsisIcon,
	ExternalLinkIcon,
	StarIcon,
	ThumbsDownIcon,
	ThumbsUpIcon,
} from "../../ui/icons/icons";
import { Menu, MenuItem, MenuTrigger } from "../../ui/Menu";
import { Toolbar } from "../../ui/Toolbar";
import { showToast } from "../../ui/toasts";
import { useChangeState } from "../list/state";
import styles from "./Reader.module.css";
import { isWebUrl } from "./reader";

/** The open article's actions. Each shows at once and rolls back with a
    toast if it fails (features/list/state.ts). */
export function ArticleToolbar({ item }: { item: Item }) {
	const changeState = useChangeState();
	const change = (body: Parameters<typeof changeState>[1]) =>
		changeState(item.id, body);
	const onAction = (key: Key) => {
		if (key === "read") change({ read: !item.read });
		if (key === "share") void share(item);
	};
	return (
		<Toolbar label={t("reader.toolbar")} className={styles.toolbar}>
			<IconToggle
				label={t("reader.star")}
				icon={<StarIcon />}
				isSelected={item.starred}
				onChange={(starred) => change({ starred })}
			/>
			<IconToggle
				label={t("reader.like")}
				icon={<ThumbsUpIcon />}
				isSelected={item.feedback === 1}
				onChange={(liked) => change({ feedback: liked ? 1 : null })}
			/>
			<IconToggle
				label={t("reader.dislike")}
				icon={<ThumbsDownIcon />}
				isSelected={item.feedback === -1}
				onChange={(disliked) => change({ feedback: disliked ? -1 : null })}
			/>
			<span className={styles.toolbarEnd}>
				{isWebUrl(item.url) && (
					<IconLink
						label={t("reader.openOriginal")}
						icon={<ExternalLinkIcon />}
						href={item.url}
					/>
				)}
				<MenuTrigger>
					<IconButton label={t("reader.more")} icon={<EllipsisIcon />} />
					<Menu onAction={onAction}>
						<MenuItem id="read">
							{t(item.read ? "reader.markUnread" : "reader.markRead")}
						</MenuItem>
						{isWebUrl(item.url) && (
							<MenuItem id="share">{t("reader.share")}</MenuItem>
						)}
					</Menu>
				</MenuTrigger>
			</span>
		</Toolbar>
	);
}

/** Shares the original's address: the system share sheet where there is
    one, else Copy link. */
async function share(item: Item) {
	if (navigator.share) {
		try {
			await navigator.share({ title: item.title, url: item.url });
		} catch {
			// Closing the share sheet rejects too, and needs no message.
		}
		return;
	}
	try {
		// The clipboard needs https (or localhost).
		if (!navigator.clipboard) throw new Error("no clipboard");
		await navigator.clipboard.writeText(item.url);
		showToast(t("reader.linkCopied"));
	} catch {
		showToast(t("reader.copyFailed"));
	}
}
