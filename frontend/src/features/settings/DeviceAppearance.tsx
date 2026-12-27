// SPDX-License-Identifier: AGPL-3.0-only

import { useDeviceAppearance } from "../../app/appearance";
import { t } from "../../lib/i18n";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { useCompactRows } from "../list/density";
import { Row } from "./Rows";

/** The appearance rows kept on this device (product §9): the theme, the
    reader's text size and the list's row density. */
export function DeviceAppearanceRows() {
	const [appearance, setAppearance] = useDeviceAppearance();
	const [isCompact, setCompact] = useCompactRows();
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
		</>
	);
}
