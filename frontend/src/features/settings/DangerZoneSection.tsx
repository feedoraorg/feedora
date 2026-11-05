import { useMutation } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useLocale } from "react-aria-components";
import { routeUrl } from "../../app/router";
import { ApiError, api } from "../../lib/api";
import { t } from "../../lib/i18n";
import { Button, DownloadButton } from "../../ui/Button";
import { Dialog, DialogActions, DialogTrigger } from "../../ui/Dialog";
import { TextField } from "../../ui/TextField";
import { CurrentPassword, FormError, messageOf } from "./AccountSection";
import { Group, Row } from "./Rows";
import styles from "./Settings.module.css";
import { isResetConfirmed } from "./sections";

/** Reset Feedora. */
export function DangerZoneSection() {
	return (
		<Group>
			<Row label={t("reset.title")} help={t("reset.help")}>
				{() => (
					<DialogTrigger>
						<Button variant="danger">{t("reset.title")}</Button>
						<Dialog title={t("reset.confirmTitle")} role="alertdialog">
							{(close) => <ResetForm onCancel={close} />}
						</Dialog>
					</DialogTrigger>
				)}
			</Row>
		</Group>
	);
}

/** The password and the word "reset", with Download database offered first.
    Once reset, setup opens, reloaded so that nothing of the old data stays. */
function ResetForm({ onCancel }: { onCancel: () => void }) {
	const { locale } = useLocale();
	const [password, setPassword] = useState("");
	const [word, setWord] = useState("");
	const reset = useMutation({
		mutationFn: () => api("post", "/api/reset", { body: { password } }),
		networkMode: "always",
		onSuccess: () => {
			forgetThisDevice();
			location.assign(routeUrl({ view: "setup" }));
		},
	});
	const error = reset.isError ? messageOf(reset.error, locale) : null;
	const wrongPassword =
		reset.error instanceof ApiError && reset.error.code === "password_wrong";
	const confirmed = isResetConfirmed(word);
	const submit = (event: FormEvent) => {
		event.preventDefault();
		if (!reset.isPending && confirmed) reset.mutate();
	};
	return (
		<form className={styles.form} onSubmit={submit}>
			<p>{t("reset.text")}</p>
			<p>{t("reset.downloadFirst")}</p>
			<div>
				<DownloadButton href="/api/database/download">
					{t("account.downloadDatabase")}
				</DownloadButton>
			</div>
			<CurrentPassword
				value={password}
				onChange={(value) => {
					setPassword(value);
					reset.reset();
				}}
				error={(wrongPassword && error) || null}
			/>
			<TextField
				label={t("reset.typeWord")}
				value={word}
				onChange={setWord}
				autoComplete="off"
				spellCheck="false"
				isRequired
			/>
			{error && !wrongPassword && <FormError>{error}</FormError>}
			<DialogActions>
				<Button onPress={onCancel}>{t("dialog.cancel")}</Button>
				<Button
					type="submit"
					variant="danger"
					isDisabled={!confirmed}
					isPending={reset.isPending}
				>
					{t("reset.title")}
				</Button>
			</DialogActions>
		</form>
	);
}

/** Forgets what this device kept, such as its theme, as on a first launch. */
function forgetThisDevice() {
	try {
		for (const key of Object.keys(localStorage)) {
			if (key.startsWith("feedora.")) localStorage.removeItem(key);
		}
	} catch {
		// Storage can be blocked by the browser: then it holds nothing.
	}
}
