import { useId, useState } from "react";
import type { Source } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { AddSourceForm } from "./AddSourceForm";
import styles from "./FirstSources.module.css";
import { SourceIcon } from "./SourceIcon";

/** The first launch's "Add your first sources": one paste box, the sources
    added so far, and a way on to the stream once there is one. */
export function FirstSources({ onDone }: { onDone: () => void }) {
	const [added, setAdded] = useState<Source[]>([]);
	const heading = useId();
	return (
		<div className={styles.page}>
			<p className={styles.intro}>{t("firstSources.intro")}</p>
			<AddSourceForm
				autoFocus
				onAdded={(source) => setAdded((sources) => [...sources, source])}
			/>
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
