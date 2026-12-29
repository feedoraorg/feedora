// SPDX-License-Identifier: AGPL-3.0-only

import { useLocale } from "react-aria-components";
import { plural, t } from "../../lib/i18n";
import { BasketIcon, HeadphonesIcon } from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import list from "../list/ItemList.module.css";
import { useStatus } from "../status/useStatus";
import { minutesLabel } from "./audio";
import { useScope } from "./choices";
import { digestMeta } from "./coverage";
import styles from "./Digests.module.css";
import { type FormChoice, scopeLabel, useDigests } from "./digests";

const REPLACE = { replace: true };

export function DigestList({
	id,
	writing,
	onShowWriting,
}: {
	id: number | null;
	writing: FormChoice | null;
	onShowWriting: () => void;
}) {
	const digests = useDigests();
	const { locale } = useLocale();
	const status = useStatus().data;
	const timeZone = status?.time_zone ?? "UTC";
	const picks = status?.picked ?? 0;
	// Picked articles shows before the digests load, or if they fail.
	return (
		<>
			<ul className={list.items}>
				{/* Picked, the articles for the next digest, always first
			    (product §8). */}
				<li className={list.row}>
					<Link href="/picked" className={`${list.link} ${styles.basket}`}>
						<span className={list.title}>
							<BasketIcon />
							{t("digests.basket")}
						</span>
						<span className={`${list.meta} ${list.wrapping}`}>
							{picks
								? plural("digests.basket.picks", picks)
								: t("digests.basket.empty")}
						</span>
					</Link>
				</li>
				{writing && (
					<WritingRow
						choice={writing}
						isCurrent={id === null}
						onPress={onShowWriting}
					/>
				)}
				{digests.data?.map((digest) => {
					const read = digest.unread === 0;
					return (
						<li key={digest.id} className={list.row}>
							<Link
								href={`/digests/${digest.id}`}
								// Another digest takes the open one's place: Back returns to
								// the list (product.md, Back).
								routerOptions={id === null ? undefined : REPLACE}
								isCurrent={digest.id === id}
								className={read ? `${list.link} ${list.read}` : list.link}
							>
								{!read && (
									<span
										role="img"
										aria-label={t("list.unread")}
										className={list.dot}
									/>
								)}
								<span className={list.title} dir="auto">
									{scopeLabel(digest)}
								</span>
								<span className={list.meta}>
									{digestMeta(digest, timeZone, locale)}
									{digest.audio_seconds !== null && (
										<span className={styles.length}>
											<HeadphonesIcon />
											{minutesLabel(digest.audio_seconds)}
										</span>
									)}
								</span>
							</Link>
						</li>
					);
				})}
			</ul>
			{digests.isError ? (
				<p className={list.empty}>{digests.error.message}</p>
			) : (
				digests.data?.length === 0 &&
				!writing && <p className={list.empty}>{t("digests.empty")}</p>
			)}
		</>
	);
}

/** The digest being written, at the top of the list until it's done. */
function WritingRow({
	choice,
	isCurrent,
	onPress,
}: {
	choice: FormChoice;
	isCurrent: boolean;
	onPress: () => void;
}) {
	return (
		<li className={list.row}>
			<Link
				href="/digests"
				isCurrent={isCurrent}
				className={list.link}
				onPress={onPress}
			>
				<span className={list.title} dir="auto">
					{scopeLabel(useScope(choice))}
				</span>
				<span className={list.meta}>{t("digests.writingRow")}</span>
			</Link>
		</li>
	);
}
