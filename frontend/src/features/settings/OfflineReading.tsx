// SPDX-License-Identifier: AGPL-3.0-only

import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useLocale } from "react-aria-components";
import { plural, t } from "../../lib/i18n";
import { timeSince } from "../../lib/time";
import { Button } from "../../ui/Button";
import { Dialog, DialogQuestion } from "../../ui/Dialog";
import { Switch } from "../../ui/Switch";
import {
	canReadOffline,
	switchOffline,
	useLibraryFacts,
	useOfflineOn,
} from "../offline/device";
import { toastFailure } from "../status/toastFailure";
import { formatSize } from "../system/size";
import { ConfirmForm } from "./ConfirmForm";
import { Row } from "./Rows";

/** Offline reading, on this device (product §5): its switch, and what it
    keeps. */
export function OfflineReadingRows() {
	const isOn = useOfflineOn();
	const canRead = canReadOffline();
	// The changes that turning it off would lose.
	const [waiting, setWaiting] = useState(0);
	const turnOff = async () => {
		const { sendChanges, waitingChanges } = await import("../offline/changes");
		await sendChanges();
		const count = await waitingChanges();
		if (count > 0) setWaiting(count);
		else switchOffline(false);
	};
	return (
		<>
			<Row
				label={t("offline.switch")}
				help={t(canRead ? "offline.help" : "offline.unavailable")}
			>
				{(labels) => (
					<Switch
						{...labels}
						isSelected={isOn}
						isDisabled={!canRead}
						onChange={(isOn) => {
							if (isOn) switchOffline(true);
							else void turnOff().catch(() => switchOffline(false));
						}}
					/>
				)}
			</Row>
			{isOn && <KeptRow />}
			<Dialog
				title={t("offline.turnOffTitle")}
				role="alertdialog"
				isOpen={waiting > 0}
				onOpenChange={() => setWaiting(0)}
			>
				{(close) => (
					<ConfirmForm
						action={t("offline.turnOff")}
						onCancel={close}
						onConfirm={() => {
							close();
							switchOffline(false);
						}}
					>
						<DialogQuestion>
							{plural("offline.turnOffText", waiting)}
						</DialogQuestion>
					</ConfirmForm>
				)}
			</Dialog>
		</>
	);
}

/** How many articles are here, their size and their time. */
function KeptRow() {
	const { locale } = useLocale();
	const facts = useLibraryFacts();
	const size = useQuery({
		queryKey: ["offline-size", facts?.at, facts?.articles],
		queryFn: async () => (await navigator.storage.estimate()).usage ?? null,
		placeholderData: (previous) => previous,
		gcTime: 0,
	}).data;
	const update = useMutation({
		mutationFn: async () =>
			(await import("../offline/library")).updateLibrary(),
		onError: (error) => toastFailure(error, t("offline.updateFailed")),
	});
	const parts = facts
		? [
				plural("offline.kept", facts.articles),
				size ? formatSize(size, locale) : null,
				t("offline.updated", {
					time: timeSince(new Date(facts.at).toISOString(), Date.now(), locale),
				}),
			]
		: [t("offline.none")];
	return (
		<Row
			label={t("offline.onDevice")}
			help={
				<>
					{parts.filter(Boolean).join(" · ")}
					{facts?.isFull && (
						<>
							<br />
							{t("offline.full")}
						</>
					)}
				</>
			}
		>
			{() => (
				<Button isPending={update.isPending} onPress={() => update.mutate()}>
					{t("offline.update")}
				</Button>
			)}
		</Row>
	);
}
