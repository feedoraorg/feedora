// SPDX-License-Identifier: AGPL-3.0-only

import { type ReactNode, useEffect, useState } from "react";
import { useLocale } from "react-aria-components";
import { plural, t } from "../../lib/i18n";
import { timeSince } from "../../lib/time";
import { PlainButton } from "../../ui/Button";
import { DialogTrigger } from "../../ui/Dialog";
import { CloudOffIcon } from "../../ui/icons/icons";
import { Popover } from "../../ui/Popover";
import { libraryFacts } from "./device";
import styles from "./OfflineMark.module.css";
import { useIsAway } from "./reach";

/** At the top of the sidebar while this device reads what it keeps, as
    Feedora can't be reached: what that is, and since when. */
export function OfflineMark() {
	const isAway = useIsAway();
	const { locale } = useLocale();
	const facts = isAway && libraryFacts();
	if (!facts) return null;
	const updated = new Date(facts.at).toISOString();
	return (
		<DialogTrigger>
			<PlainButton className={styles.mark}>
				<CloudOffIcon />
				{t("offline.mark")}
			</PlainButton>
			<Popover label={t("offline.mark")} placement="bottom end">
				<div className={styles.about}>
					<p>{t("offline.about")}</p>
					<p className={styles.facts}>
						{plural("offline.kept", facts.articles)}
						<br />
						{t("offline.updated", {
							time: timeSince(updated, Date.now(), locale),
						})}
						<Waiting />
					</p>
				</div>
			</Popover>
		</DialogTrigger>
	);
}

/** How many changes wait for Feedora, if any. */
function Waiting() {
	const [count, setCount] = useState(0);
	useEffect(() => {
		import("./changes")
			.then(({ waitingChanges }) => waitingChanges())
			.then(setCount)
			.catch(() => {});
	}, []);
	if (count === 0) return null;
	return (
		<>
			<br />
			{plural("offline.waiting", count)}
		</>
	);
}

/** The icon of the button that shows the sidebar, with a small mark over it
    while OfflineMark shows there. */
export function OfflineBadge({ children }: { children: ReactNode }) {
	const isAway = useIsAway();
	return (
		<span className={styles.badged}>
			{children}
			{isAway && (
				<span className={styles.badge}>
					<CloudOffIcon />
				</span>
			)}
		</span>
	);
}
