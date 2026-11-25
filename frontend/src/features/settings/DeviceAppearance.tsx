import { useListLayoutChoice } from "../../app/listLayout";
import { t } from "../../lib/i18n";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { useCompactRows } from "../list/density";
import { Group, Row } from "./Rows";

/** The appearance kept on this device (product §5): the list's row
    density and the layout of the list and reader. */
export function DeviceAppearance() {
	const [isCompact, setCompact] = useCompactRows();
	const [isList, setList] = useListLayoutChoice();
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
			<Row label={t("settings.layout")} help={t("settings.layoutHelp")}>
				{(labels) => (
					<SegmentedControl
						{...labels}
						options={[
							{ id: "split", label: t("settings.layout.split") },
							{ id: "list", label: t("settings.layout.list") },
						]}
						value={isList ? "list" : "split"}
						onChange={(id) => setList(id === "list")}
					/>
				)}
			</Row>
		</Group>
	);
}
