import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useLocale } from "react-aria-components";
import { forgetDeviceChoices, reloadPage } from "../../app/deviceReset";
import { api } from "../../lib/api";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions, DialogTrigger } from "../../ui/Dialog";
import { showToast } from "../../ui/toasts";
import { FormError, messageOf } from "./AccountSection";
import { Row } from "./Rows";
import styles from "./Settings.module.css";
import { SETTINGS_KEY } from "./useSettings";

/** Reset this device's settings: what this browser keeps for Feedora. */
export function ResetDeviceRow() {
	return (
		<Row label={t("deviceReset.title")} help={t("deviceReset.help")}>
			{() => (
				<DialogTrigger>
					<Button variant="dangerOutline" aria-label={t("deviceReset.title")}>
						{t("dialog.opens", { action: t("preferences.reset") })}
					</Button>
					<Dialog title={t("deviceReset.confirmTitle")} role="alertdialog">
						{(close) => (
							<div className={styles.form}>
								<p>{t("deviceReset.text")}</p>
								<DialogActions>
									<Button onPress={close}>{t("dialog.cancel")}</Button>
									<Button
										variant="danger"
										onPress={() => {
											forgetDeviceChoices();
											close();
											// Every choice read since the start reads its default.
											reloadPage();
										}}
									>
										{t("preferences.reset")}
									</Button>
								</DialogActions>
							</div>
						)}
					</Dialog>
				</DialogTrigger>
			)}
		</Row>
	);
}

/** Reset all settings: the server's, and each device's at its next start. */
export function ResetSettingsRow() {
	return (
		<Row label={t("settingsReset.title")} help={t("settingsReset.help")}>
			{() => (
				<DialogTrigger>
					<Button variant="dangerOutline" aria-label={t("settingsReset.title")}>
						{t("dialog.opens", { action: t("preferences.reset") })}
					</Button>
					<Dialog title={t("settingsReset.confirmTitle")} role="alertdialog">
						{(close) => <ResetSettings onDone={close} />}
					</Dialog>
				</DialogTrigger>
			)}
		</Row>
	);
}

/** What goes and what stays, then Reset. The answer's reset time makes this
    device forget its own choices and reload (useAppearance). */
function ResetSettings({ onDone }: { onDone: () => void }) {
	const { locale } = useLocale();
	const queryClient = useQueryClient();
	const reset = useMutation({
		mutationFn: () => api("post", "/api/settings/reset"),
		networkMode: "always",
		onSuccess: (settings) => {
			onDone();
			showToast(t("settingsReset.done"));
			queryClient.setQueryData(SETTINGS_KEY, settings);
		},
	});
	const error = reset.isError ? messageOf(reset.error, locale) : null;
	return (
		<div className={styles.form}>
			<p>{t("settingsReset.text")}</p>
			{error && <FormError>{error}</FormError>}
			<DialogActions>
				<Button onPress={onDone}>{t("dialog.cancel")}</Button>
				<Button
					variant="danger"
					isPending={reset.isPending}
					onPress={() => reset.mutate()}
				>
					{t("preferences.reset")}
				</Button>
			</DialogActions>
		</div>
	);
}
