import { type ReactNode, useState } from "react";
import type { Source } from "../../lib/apiTypes";
import {
	BookmarkIcon,
	FacebookIcon,
	GlobeIcon,
	HackerNewsIcon,
	RssIcon,
	XLogoIcon,
	YouTubeIcon,
} from "../../ui/icons/icons";
import styles from "./SourceIcon.module.css";

const ICONS: Record<Source["kind"], () => ReactNode> = {
	rss: RssIcon,
	hn: HackerNewsIcon,
	youtube: YouTubeIcon,
	x: XLogoIcon,
	facebook: FacebookIcon,
	pages: BookmarkIcon,
	web: GlobeIcon,
};

export type SourceIconProps = {
	kind: Source["kind"];
	/** The site's icon, if it has one. */
	src: string | null;
};

/** The site's icon, else, or if it doesn't load, the default icon of the
    source's kind. */
export function SourceIcon({ kind, src }: SourceIconProps) {
	const [failed, setFailed] = useState<string | null>(null);
	if (!src || failed === src) {
		const Icon = ICONS[kind];
		return <Icon />;
	}
	return (
		<img
			src={src}
			alt=""
			width={18}
			height={18}
			referrerPolicy="no-referrer"
			className={styles.icon}
			onError={() => setFailed(src)}
		/>
	);
}
