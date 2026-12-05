import type { ReactNode } from "react";
import type { Scope, Source } from "../../lib/apiTypes";
import {
	BookmarkIcon,
	FacebookIcon,
	GlobeIcon,
	HackerNewsIcon,
	MailIcon,
	RssIcon,
	XLogoIcon,
	YouTubeIcon,
} from "../../ui/icons/icons";

type Kind = Source["kind"];
/** The kinds a filter can be limited to: every kind but Saved pages. */
export type FilterKind = Scope["kinds"][number];

type KindTraits<K extends Kind> = {
	/** The icon of a source of the kind without a site icon of its own. */
	icon: () => ReactNode;
	/** Whether a filter can be limited to it, as `filters.scope.<kind>`: true
	    exactly for the kinds the API's filter scope takes. */
	filters: K extends FilterKind ? true : false;
};

/** Every source kind, in the order filters offer them (architecture §7.7): a
    new kind is one row here, and its `kind.<name>` and `filters.scope.<name>`
    strings. */
export const SOURCE_KINDS: { [K in Kind]: KindTraits<K> } = {
	rss: { icon: RssIcon, filters: true },
	hn: { icon: HackerNewsIcon, filters: true },
	youtube: { icon: YouTubeIcon, filters: true },
	x: { icon: XLogoIcon, filters: true },
	facebook: { icon: FacebookIcon, filters: true },
	mail: { icon: MailIcon, filters: true },
	web: { icon: GlobeIcon, filters: true },
	pages: { icon: BookmarkIcon, filters: false },
};

export const FILTER_KINDS: readonly FilterKind[] = (
	Object.keys(SOURCE_KINDS) as Kind[]
).filter((kind): kind is FilterKind => SOURCE_KINDS[kind].filters);
