import { type ReactNode, useRef } from "react";
import type { ListView } from "../../app/boot";
import type { ListRoute } from "../../app/router";
import { t } from "../../lib/i18n";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { useStatus } from "../status/useStatus";
import { useUnreadOnly } from "./filter";
import { ItemList } from "./ItemList";
import { itemsKey } from "./items";

const FILTERS = [
	{ id: "unread", label: t("list.filter.unread") },
	{ id: "all", label: t("list.filter.all") },
] as const;

export type ListPaneProps = {
	route: ListRoute;
	view: ListView;
	/** The pane's header, with the list's controls at its end. */
	header: (controls: ReactNode) => ReactNode;
	className?: string;
};

/** The list pane: header with Unread | All (except in Starred) and the
    articles. */
export function ListPane({ route, view, header, className }: ListPaneProps) {
	const status = useStatus().data;
	const [unread, setUnread] = useUnreadOnly(view);
	const pane = useRef<HTMLElement>(null);

	const controls = view.view !== "starred" && (
		<SegmentedControl
			label={t("list.filter")}
			options={FILTERS}
			value={unread ? "unread" : "all"}
			onChange={(value) => {
				pane.current?.scrollTo({ top: 0 });
				setUnread(value === "unread");
			}}
		/>
	);

	return (
		<section ref={pane} className={className} aria-label={t("pane.list")}>
			{header(controls)}
			<ItemList
				// Each view and choice is its own list, starting at the top.
				key={`${itemsKey(view, unread).join()}`}
				route={route}
				view={view}
				unread={unread}
				timeZone={status?.time_zone ?? "UTC"}
				scrollRoot={pane}
				onShowAll={() => setUnread(false)}
			/>
		</section>
	);
}
