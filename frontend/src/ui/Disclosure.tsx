import type { ReactNode } from "react";
import {
	Disclosure as AriaDisclosure,
	Button,
	DisclosurePanel,
	Heading,
} from "react-aria-components";
import styles from "./Disclosure.module.css";
import { ChevronDownIcon } from "./icons/icons";

/** Content folded away under a button that names it, closed at first. */
export function Disclosure({
	title,
	children,
}: {
	title: string;
	children: ReactNode;
}) {
	return (
		<AriaDisclosure>
			<Heading level={4} className={styles.heading}>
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
