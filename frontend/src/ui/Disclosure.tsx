// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode } from "react";
import {
	Disclosure as AriaDisclosure,
	Button,
	DisclosurePanel,
	Heading,
} from "react-aria-components";
import styles from "./Disclosure.module.css";
import { ChevronDownIcon } from "./icons/icons";

/** Content folded away under a button that names it, closed at first unless
    its caller holds `isOpen`; its heading at `level`, 4 unless under a
    heading of that level itself. */
export function Disclosure({
	title,
	children,
	level = 4,
	isOpen,
	onOpenChange,
}: {
	title: string;
	children: ReactNode;
	level?: 4 | 5 | 6;
	isOpen?: boolean;
	onOpenChange?: (isOpen: boolean) => void;
}) {
	return (
		<AriaDisclosure isExpanded={isOpen} onExpandedChange={onOpenChange}>
			<Heading level={level} className={styles.heading}>
				<Button slot="trigger" className={styles.trigger}>
					<ChevronDownIcon />
					{title}
				</Button>
			</Heading>
			<DisclosurePanel className={styles.panel}>{children}</DisclosurePanel>
		</AriaDisclosure>
	);
}

/** A disclosure laid out by its caller and opened from outside, such as a
    list's heading: among its children, the button with `slot="trigger"`
    shows and hides its FoldPanel. It adds no box of its own. */
export function Fold({
	isOpen,
	onOpenChange,
	children,
}: {
	isOpen: boolean;
	onOpenChange: (isOpen: boolean) => void;
	children: ReactNode;
}) {
	return (
		<AriaDisclosure
			isExpanded={isOpen}
			onExpandedChange={onOpenChange}
			className={styles.fold}
		>
			{children}
		</AriaDisclosure>
	);
}

/** What a Fold shows while open, named by its button. Closed, it takes no
    room: its caller leaves the content out. */
export function FoldPanel({ children }: { children: ReactNode }) {
	return (
		<DisclosurePanel className={styles.foldPanel}>{children}</DisclosurePanel>
	);
}
