import { useDeviceAppearance } from "../../app/appearance";
import { useListLayoutChoice } from "../../app/listLayout";
import { t } from "../../lib/i18n";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { useCompactRows } from "../list/density";
import { Row } from "./Rows";

/** The appearance rows kept on this device (product §9): the theme, the
    reader's text size, the list's row density and the layout of the list and
    reader. */
export function DeviceAppearanceRows() {
	const [appearance, setAppearance] = useDeviceAppearance();
	const [isCompact, setCompact] = useCompactRows();
	const [isList, setList] = useListLayoutChoice();
	return (
		<>
			<Row label={t("settings.theme")}>
				{(labels) => (
					<SegmentedControl
						{...labels}
						options={[
							{ id: "light", label: t("settings.theme.light") },
							{ id: "dark", label: t("settings.theme.dark") },
							{ id: "system", label: t("settings.theme.system") },
						]}
						value={appearance.theme}
						onChange={(theme) => setAppearance({ theme })}
					/>
				)}
			</Row>
			<Row label={t("settings.readerSize")} help={t("settings.readerSizeHelp")}>
				{(labels) => (
					<SegmentedControl
						{...labels}
						options={[
							{ id: "s", label: t("settings.readerSize.s") },
							{ id: "m", label: t("settings.readerSize.m") },
							{ id: "l", label: t("settings.readerSize.l") },
						]}
						value={appearance.reader_size}
						onChange={(reader_size) => setAppearance({ reader_size })}
					/>
				)}
			</Row>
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
		</>
	);
}
