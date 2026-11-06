import { useQuery } from "@tanstack/react-query";
import { useLocale } from "react-aria-components";
import { api } from "../../lib/api";
import { t } from "../../lib/i18n";
import { Group, Row } from "../settings/Rows";
import styles from "./System.module.css";
import { formatVital, overallRating } from "./vitals";

const DEVICES = ["phone", "desktop"] as const;

/** How fast Feedora is on the user's own devices: one line per device with
    its worst rating and the 75th percentiles of the last 28 days. */
export function VitalsGroup() {
	const { locale } = useLocale();
	const vitals = useQuery({
		queryKey: ["vitals"],
		queryFn: ({ signal }) => api("get", "/api/vitals", { signal }),
	});
	const data = vitals.data?.vitals;
	const measured = DEVICES.map((device) => ({
		device,
		values: data?.filter((vital) => vital.device === device) ?? [],
	})).filter(({ values }) => values.length > 0);
	return (
		<Group title={t("system.vitals")} description={t("system.vitalsHelp")}>
			{vitals.isError && (
				<p className={styles.item}>
					{t("system.loadFailed", { error: vitals.error.message })}
				</p>
			)}
			{data && measured.length === 0 && (
				<p className={styles.item}>{t("system.noVitals")}</p>
			)}
			{measured.map(({ device, values }) => {
				const rating = overallRating(values);
				return (
					<Row
						key={device}
						label={t(`system.device.${device}`)}
						help={values
							.map((vital) => `${vital.metric} ${formatVital(vital, locale)}`)
							.join(" · ")}
					>
						{() => (
							<span
								className={
									rating === "good"
										? styles.value
										: rating === "poor"
											? styles.bad
											: styles.badge
								}
							>
								{t(`system.rating.${rating}`)}
							</span>
						)}
					</Row>
				);
			})}
		</Group>
	);
}
