// SPDX-License-Identifier: AGPL-3.0-only

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { forgetDeviceChoices, reloadPage } from "../../app/deviceReset";
import { api } from "../../lib/api";
import { t } from "../../lib/i18n";
import { DialogQuestion } from "../../ui/Dialog";
import { showToast } from "../../ui/toasts";
import { ConfirmForm, DangerRow } from "./ConfirmForm";
import { SETTINGS_KEY } from "./useSettings";

/** Reset this device's settings: what this browser keeps for Feedora. */
export function ResetDeviceRow() {
	return (
		<DangerRow
			label={t("deviceReset.title")}
			help={t("deviceReset.help")}
			action={t("preferences.reset")}
			question={t("deviceReset.confirmTitle")}
		>
			{(close) => (
				<ConfirmForm
					action={t("preferences.reset")}
					onCancel={close}
					onConfirm={() => {
						forgetDeviceChoices();
						close();
						// Every choice read since the start reads its default.
						reloadPage();
					}}
				>
					<DialogQuestion>{t("deviceReset.text")}</DialogQuestion>
				</ConfirmForm>
			)}
		</DangerRow>
	);
}

/** Reset all settings: the server's, and each device's at its next start. */
export function ResetSettingsRow() {
	return (
		<DangerRow
			label={t("settingsReset.title")}
			help={t("settingsReset.help")}
			action={t("preferences.reset")}
			question={t("settingsReset.confirmTitle")}
		>
			{(close) => <ResetSettings onDone={close} />}
		</DangerRow>
	);
}

/** The answer's reset time makes this device forget its own choices and reload
    (useAppearance). */
function ResetSettings({ onDone }: { onDone: () => void }) {
	const queryClient = useQueryClient();
	const reset = useMutation({
		mutationFn: () => api("post", "/api/settings/reset"),
		onSuccess: (settings) => {
			onDone();
			showToast(t("settingsReset.done"));
			queryClient.setQueryData(SETTINGS_KEY, settings);
		},
	});
	return (
		<ConfirmForm
			action={t("preferences.reset")}
			error={reset.error}
			isPending={reset.isPending}
			onCancel={onDone}
			onConfirm={() => reset.mutate()}
		>
			<DialogQuestion>{t("settingsReset.text")}</DialogQuestion>
		</ConfirmForm>
	);
}
