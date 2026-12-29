// SPDX-License-Identifier: AGPL-3.0-only

import type { Item } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button, LinkButton } from "../../ui/Button";
import { Notice } from "../../ui/Card";
import { GlobeIcon, HackerNewsIcon } from "../../ui/icons/icons";
import styles from "./Reader.module.css";
import { siteOf } from "./reader";
import { useTextChange } from "./textChange";

/** Whose words the text under it is, on a Hacker News article (product §5,
    Hacker News labels). The page's own label, after a post, is the
    renderer's (markdown.ts). */
export function TextLabel({ item }: { item: Item }) {
	const shown = item.hacker_news?.text;
	if (!shown) return null;
	const author = item.hacker_news?.author;
	return (
		<h3 className={styles.textLabel}>
			{shown === "page" ? <GlobeIcon /> : <HackerNewsIcon />}
			<span>
				{shown === "page"
					? t("reader.hackerNews.article", { site: siteOf(item.url) })
					: author
						? t("reader.hackerNews.post", { author })
						: t("reader.hackerNews.postAlone")}
			</span>
		</h3>
	);
}

/** The page a Hacker News post links to, while it isn't shown: where it
    leads, and Load page when it wasn't asked for. */
export function LinkCard({
	item,
	onLoaded,
}: {
	item: Item;
	/** The page's text came, and this card goes with its focused button. */
	onLoaded: () => void;
}) {
	const { change, isPending } = useTextChange({
		onChanged: onLoaded,
		refetchFailed: "reader.hackerNews.unreadable",
	});
	const link = item.hacker_news?.link;
	if (!link) return null;
	return (
		<Notice
			icon={<GlobeIcon />}
			action={
				<span className={styles.linkActions}>
					{link === "not_loaded" && (
						<Button
							isPending={isPending}
							onPress={() => change(item.id, "refetch")}
						>
							{t("reader.hackerNews.load")}
						</Button>
					)}
					<LinkButton href={item.url} isExternal>
						{t("reader.openOriginal")}
					</LinkButton>
				</span>
			}
		>
			<strong className={styles.linkSite}>
				{t("reader.hackerNews.linksTo", { site: siteOf(item.url) })}
			</strong>
			<span className={styles.linkState}>
				{t(
					link === "not_loaded"
						? "reader.hackerNews.notLoaded"
						: "reader.hackerNews.unreadable",
				)}
			</span>
		</Notice>
	);
}
