import type { ReactNode } from "react";
import { Button } from "react-aria-components";
import { ChevronDownIcon } from "./icons/icons";
import styles from "./NavSection.module.css";

export type NavSectionProps = {
	title: string;
	isFolded: boolean;
	onFoldedChange: (isFolded: boolean) => void;
	/** Shown after the title while folded, when above 0: what the hidden
	    rows count together. */
	count?: number;
	/** Buttons at the end of the heading's row, shown folded or not. */
	actions?: ReactNode;
	/** The section's list, left out while folded. */
	children: ReactNode;
};

/** A section of a navigation list, under a heading that folds it away. */
export function NavSection({
	title,
	isFolded,
	onFoldedChange,
	count = 0,
	actions,
	children,
}: NavSectionProps) {
	return (
		<>
			<div className={styles.row}>
				<h2 className={styles.heading}>
					<Button
						className={styles.trigger}
						aria-expanded={!isFolded}
						onPress={() => onFoldedChange(!isFolded)}
					>
						<ChevronDownIcon />
						{title}
						{isFolded && count > 0 && (
							<span className={styles.count}>{count}</span>
						)}
					</Button>
				</h2>
				{actions}
			</div>
			{!isFolded && children}
		</>
	);
}
