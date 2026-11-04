import { type ReactNode, useId } from "react";
import { t } from "../../lib/i18n";
import { useStatus } from "../status/useStatus";
import styles from "./Settings.module.css";
import type { Section } from "./sections";

/** The settings of a section. */
export function SectionContent({ section }: { section: Section }) {
	const timeZone = useStatus().data?.time_zone;
	switch (section) {
		case "reading":
			// The status poll, started first, brings the time zone.
			return (
				timeZone && (
					<Group>
						<Row
							label={t("settings.timeZone")}
							help={t("settings.timeZoneHelp")}
						>
							{() => <span className={styles.value}>{timeZone}</span>}
						</Row>
					</Group>
				)
			);
	}
}

/** A card of settings. */
function Group({ children }: { children: ReactNode }) {
	return (
		<div className={styles.group}>
			<div className={styles.card}>{children}</div>
		</div>
	);
}

type Labels = { "aria-labelledby": string; "aria-describedby"?: string };

/** One setting: its label and help, and the control, which they name and
    describe. */
function Row({
	label,
	help,
	children,
}: {
	label: string;
	help?: string;
	children: (labels: Labels) => ReactNode;
}) {
	const id = useId();
	return (
		<div className={styles.row}>
			<div className={styles.text}>
				<span id={`${id}-label`} className={styles.label}>
					{label}
				</span>
				{help && (
					<p id={`${id}-help`} className={styles.help}>
						{help}
					</p>
				)}
			</div>
			<div className={styles.control}>
				{children({
					"aria-labelledby": `${id}-label`,
					"aria-describedby": help ? `${id}-help` : undefined,
				})}
			</div>
		</div>
	);
}
