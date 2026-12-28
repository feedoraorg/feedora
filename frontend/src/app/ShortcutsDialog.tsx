// SPDX-License-Identifier: AGPL-3.0-only

import { Fragment, useEffect, useState } from "react";
import { t } from "../lib/i18n";
import {
	areShortcutsOn,
	keyName,
	SHORTCUTS,
	setShortcutsOn,
	shortcutGroups,
} from "../lib/shortcuts";
import { Button } from "../ui/Button";
import { Dialog, DialogActions } from "../ui/Dialog";
import { Switch } from "../ui/Switch";
import styles from "./ShortcutsDialog.module.css";

const GROUPS = shortcutGroups();

export type ShortcutsDialogProps = {
	isOpen: boolean;
	onOpenChange: (isOpen: boolean) => void;
};

/** The keyboard shortcuts by group, from the shortcut table, and the switch
    that turns them off on this device. Escape, `?` or a click outside closes
    it. */
export function ShortcutsDialog({
	isOpen,
	onOpenChange,
}: ShortcutsDialogProps) {
	// The table's handlers ignore keys pressed in a dialog.
	useEffect(() => {
		if (!isOpen) return;
		const onKeyDown = (event: KeyboardEvent) => {
			const { key, ctrlKey, altKey, metaKey, repeat, isComposing } = event;
			if (
				key !== "?" ||
				!areShortcutsOn() ||
				ctrlKey ||
				altKey ||
				metaKey ||
				repeat ||
				isComposing
			) {
				return;
			}
			event.preventDefault();
			onOpenChange(false);
		};
		document.addEventListener("keydown", onKeyDown);
		return () => document.removeEventListener("keydown", onKeyDown);
	}, [isOpen, onOpenChange]);

	return (
		<Dialog
			title={t("shortcuts.title")}
			isOpen={isOpen}
			onOpenChange={onOpenChange}
			isWide
		>
			{(close) => (
				<>
					<SingleKeySwitch />
					<div className={styles.groups}>
						{GROUPS.map(([group, ids]) => (
							<section key={group}>
								<h3 className={styles.heading}>
									{t(`shortcuts.group.${group}`)}
								</h3>
								<dl className={styles.list}>
									{ids.map((id) => (
										<Fragment key={id}>
											<dt>
												{SHORTCUTS[id].keys.map((key, index) => (
													<Fragment key={key}>
														{index > 0 && ` ${t("shortcuts.or")} `}
														<kbd className={styles.key}>{keyName(key)}</kbd>
													</Fragment>
												))}
											</dt>
											<dd>{t(SHORTCUTS[id].label)}</dd>
										</Fragment>
									))}
								</dl>
							</section>
						))}
					</div>
					<DialogActions>
						<Button onPress={close}>{t("shortcuts.closeHelp")}</Button>
					</DialogActions>
				</>
			)}
		</Dialog>
	);
}

function SingleKeySwitch() {
	const [isOn, setOn] = useState(areShortcutsOn);
	return (
		<div>
			<Switch
				isSelected={isOn}
				onChange={(on) => {
					setShortcutsOn(on);
					setOn(on);
				}}
				aria-describedby="single-key-help"
			>
				{t("shortcuts.singleKey")}
			</Switch>
			<p id="single-key-help" className={styles.help}>
				{t("shortcuts.singleKeyHelp")}
			</p>
		</div>
	);
}
