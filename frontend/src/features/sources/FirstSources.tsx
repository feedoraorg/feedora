// SPDX-License-Identifier: AGPL-3.0-only

import { useId, useState } from "react";
import type { Source } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { announceSaved } from "../pages/saved";
import { AddSourceForm } from "./AddSourceForm";
import styles from "./FirstSources.module.css";
import { ImportOpmlButton } from "./OpmlImport";
import { SourceIcon } from "./SourceIcon";

/** The first launch's "Add your first sources": one paste box, OPML import,
    the sources added so far, and a way on to the stream once there is one. */
export function FirstSources({ onDone }: { onDone: () => void }) {
	const [added, setAdded] = useState<Source[]>([]);
	const heading = useId();
	return (
		<div className={styles.page}>
			<p className={styles.intro}>{t("firstSources.intro")}</p>
			<AddSourceForm
				autoFocus
				onAdded={(source) => setAdded((sources) => [...sources, source])}
				onSaved={(saved) => {
					// Saved pages is listed once, however many pages are saved.
					setAdded((sources) => [
						...sources.filter((source) => source.id !== saved.source.id),
						saved.source,
					]);
					announceSaved(saved);
				}}
			/>
			<div className={styles.import}>
				<p className={styles.intro}>{t("firstSources.import")}</p>
				<ImportOpmlButton
					onImported={({ added }) =>
						setAdded((sources) => [...sources, ...added])
					}
				/>
			</div>
			{added.length > 0 && (
				<section aria-labelledby={heading}>
					<h2 id={heading} className={styles.heading}>
						{t("firstSources.added")}
					</h2>
					<ul className={styles.added}>
						{added.map((source) => (
							<li key={source.id}>
								<SourceIcon kind={source.kind} src={source.icon_url} />
								<span dir="auto">{source.title}</span>
							</li>
						))}
					</ul>
					<Button variant="primary" onPress={onDone}>
						{t("firstSources.done")}
					</Button>
				</section>
			)}
		</div>
	);
}
