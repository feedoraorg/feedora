import type { ReactNode } from "react";
import {
	Tabs as AriaTabs,
	Tab,
	TabList,
	TabPanel,
} from "react-aria-components";
import styles from "./Tabs.module.css";

export type TabItem<K extends string> = {
	id: K;
	label: string;
	/** Before the label, such as the sparkle of what a model writes. */
	icon?: ReactNode;
};

/** Tabs, one always selected, over the selected one's panel: arrow keys
    move between them. On a narrow screen the row stays on one line and
    scrolls sideways. */
export function Tabs<K extends string>({
	label,
	tabs,
	selected,
	onChange,
	children,
}: {
	label: string;
	tabs: readonly TabItem<K>[];
	selected: K;
	onChange: (selected: K) => void;
	/** The selected tab's panel. */
	children: ReactNode;
}) {
	return (
		<AriaTabs
			selectedKey={selected}
			onSelectionChange={(key) => onChange(key as K)}
		>
			<TabList aria-label={label} className={styles.list}>
				{tabs.map((tab) => (
					<Tab key={tab.id} id={tab.id} className={styles.tab}>
						{tab.icon}
						{tab.label}
					</Tab>
				))}
			</TabList>
			{/* One panel per tab, as their aria-controls name; only the
			    selected one renders. */}
			{tabs.map((tab) => (
				<TabPanel key={tab.id} id={tab.id} className={styles.panel}>
					{children}
				</TabPanel>
			))}
		</AriaTabs>
	);
}
