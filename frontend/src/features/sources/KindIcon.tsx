import type { ReactNode } from "react";
import type { Source } from "../../lib/apiTypes";
import { HackerNewsIcon, RssIcon } from "../../ui/icons/icons";

const ICONS: Record<Source["kind"], () => ReactNode> = {
	rss: RssIcon,
	hn: HackerNewsIcon,
};

/** The default icon of a source's kind. */
export function KindIcon({ kind }: { kind: Source["kind"] }) {
	const Icon = ICONS[kind];
	return <Icon />;
}
