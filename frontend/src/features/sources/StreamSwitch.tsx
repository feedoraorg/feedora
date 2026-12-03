import { t } from "../../lib/i18n";
import { Switch } from "../../ui/Switch";
import styles from "./SourceDetails.module.css";

/** Show in Stream in Source details (product §2): off, the source's articles
    stay out of Stream and Today. */
export function StreamSwitch({
	sourceId,
	isSelected,
	onChange,
}: {
	sourceId: number;
	isSelected: boolean;
	onChange: (isSelected: boolean) => void;
}) {
	return (
		<div className={styles.field}>
			<Switch
				isSelected={isSelected}
				aria-describedby={`in-stream-help-${sourceId}`}
				onChange={onChange}
			>
				{t("sourceDetails.inStream")}
			</Switch>
			<span id={`in-stream-help-${sourceId}`} className={styles.help}>
				{t("sourceDetails.inStreamHelp")}
			</span>
		</div>
	);
}
