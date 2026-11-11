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
