import { t } from "../../lib/i18n";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { useCompactRows } from "../list/density";
import { Group, Row } from "./Rows";

/** The appearance kept on this device (product §5): the list's row
    density. */
export function DeviceAppearance() {
	const [isCompact, setCompact] = useCompactRows();
	return (
		<Group title={t("settings.thisDevice")}>
			<Row label={t("settings.density")} help={t("settings.densityHelp")}>
				{(labels) => (
					<SegmentedControl
						{...labels}
						options={[
							{ id: "comfortable", label: t("settings.density.comfortable") },
							{ id: "compact", label: t("settings.density.compact") },
						]}
						value={isCompact ? "compact" : "comfortable"}
						onChange={(id) => setCompact(id === "compact")}
					/>
				)}
			</Row>
		</Group>
	);
}
