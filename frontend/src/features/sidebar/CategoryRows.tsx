import { type ReactNode, useState } from "react";
import { type Route, routeUrl } from "../../app/router";
import type { Category } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Fold, FoldPanel } from "../../ui/Disclosure";
import { IconButton } from "../../ui/IconButton";
import {
	ChevronDownIcon,
	ChevronRightIcon,
	FolderIcon,
} from "../../ui/icons/icons";
import { NavLink } from "../../ui/NavLink";
import { useStoredChoice } from "../list/filter";
import styles from "./Sidebar.module.css";

/** A category's row in Sources, with its unread total and a chevron showing
    its sources' rows, `children`, under it (product §5). Shown or hidden is
    remembered on the device; its sources show while one of them is the
    current view, until the chevron is pressed. */
export function CategoryRows({
	category,
	count,
	route,
	onNavigate,
	sourceIds,
	children,
}: {
	category: Category;
	count?: number;
	route: Route;
	onNavigate?: () => void;
	sourceIds: readonly number[];
	children: ReactNode;
}) {
	const key = `feedora.sidebar.category.${category.id}`;
	const [isStoredOpen, setStoredOpen] = useStoredChoice(key, "open", () => {
		try {
			return localStorage.getItem(key) !== null;
		} catch {
			return false;
		}
	});
	const holdsCurrent = route.view === "source" && sourceIds.includes(route.id);
	// Opened for the current view when it changes, or when the current
	// source comes in (moved here, or the sources loaded after), until the
	// chevron is pressed, as the sidebar's sections do.
	const current = `${"id" in route ? `${route.view}/${route.id}` : route.view}:${holdsCurrent}`;
	const [shown, setShown] = useState<string | null>(null);
	const [isHeld, setHeld] = useState(holdsCurrent);
	if (current !== shown) {
		setShown(current);
		setHeld(holdsCurrent);
	}
	const isOpen = isStoredOpen || isHeld;
	return (
		<li>
			<Fold
				isOpen={isOpen}
				onOpenChange={(open) => {
					setHeld(false);
					setStoredOpen(open);
				}}
			>
				<div className={styles.category}>
					<NavLink
						href={routeUrl({ view: "category", id: category.id, itemId: null })}
						icon={<FolderIcon />}
						count={count}
						isCurrent={route.view === "category" && route.id === category.id}
						onPress={onNavigate}
						routerOptions={{ as: "view" }}
					>
						<span dir="auto" title={category.name}>
							{category.name}
						</span>
					</NavLink>
					<IconButton
						slot="trigger"
						label={t("sidebar.categorySources", { name: category.name })}
						icon={isOpen ? <ChevronDownIcon /> : <ChevronRightIcon />}
					/>
				</div>
				<FoldPanel>
					{isOpen && (
						<ul className={`${styles.list} ${styles.children}`}>{children}</ul>
					)}
				</FoldPanel>
			</Fold>
		</li>
	);
}
