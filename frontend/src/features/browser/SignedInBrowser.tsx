import { useMutation } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useLocale } from "react-aria-components";
import { navigate } from "../../app/router";
import { api } from "../../lib/api";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions, DialogTrigger } from "../../ui/Dialog";
import { TextField } from "../../ui/TextField";
import { showToast } from "../../ui/toasts";
import { FormError, messageOf } from "../settings/AccountSection";
import { Group, Row } from "../settings/Rows";
import settings from "../settings/Settings.module.css";
import { useStatus } from "../status/useStatus";
import styles from "./SignedInBrowser.module.css";

/** Settings › Account & sign-ins › Signed-in browser (`#browser`), when one
    is set up: sign in to a site, or out of every one; while it doesn't
    answer, only that it isn't reachable, where the System page's link
    lands. */
export function SignedInBrowser() {
	const browser = useStatus().data?.browser;
	const [address, setAddress] = useState("");
	if (browser === "unreachable") {
		return (
			<Group
				title={t("browser.title")}
				description={t("browser.help")}
				anchor="browser"
			>
				<Row label={t("system.browserLost")} help={t("system.browserLostHelp")}>
					{() => null}
				</Row>
			</Group>
		);
	}
	if (browser !== "ready" && browser !== "signing_in") return null;
	const isOpen = browser === "signing_in";

	const signIn = (event: FormEvent) => {
		event.preventDefault();
		const url = address.trim();
		if (url) navigate({ view: "signIn", url });
	};

	return (
		<Group
			title={t("browser.title")}
			description={t("browser.help")}
			anchor="browser"
		>
			{isOpen ? (
				<Row label={t("browser.open")} help={t("browser.openHelp")}>
					{(labels) => (
						<Button
							{...labels}
							onPress={() => navigate({ view: "signIn", url: null })}
						>
							{t("browser.show")}
						</Button>
					)}
				</Row>
			) : (
				<form className={styles.signIn} onSubmit={signIn}>
					<TextField
						label={t("browser.address")}
						placeholder="reddit.com"
						inputMode="url"
						autoComplete="off"
						value={address}
						onChange={setAddress}
					/>
					<Button type="submit" variant="primary" isDisabled={!address.trim()}>
						{t("browser.signIn")}
					</Button>
				</form>
			)}
			<Row label={t("browser.signOut")} help={t("browser.signOutHelp")}>
				{(labels) => (
					<DialogTrigger>
						{/* While a sign-in is open, the dialog says why it waits. */}
						<Button variant="dangerOutline" {...labels}>
							{t("dialog.opens", { action: t("browser.signOut") })}
						</Button>
						<Dialog title={t("browser.signOutTitle")} role="alertdialog">
							{(close) => <SignOut onDone={close} />}
						</Dialog>
					</DialogTrigger>
				)}
			</Row>
		</Group>
	);
}

function SignOut({ onDone }: { onDone: () => void }) {
	const { locale } = useLocale();
	const signOut = useMutation({
		mutationFn: () => api("post", "/api/browser/sign-out-all"),
		networkMode: "always",
		onSuccess: () => {
			onDone();
			showToast(t("browser.signedOut"));
		},
	});
	const error = signOut.isError ? messageOf(signOut.error, locale) : null;
	return (
		<div className={settings.form}>
			<p>{t("browser.signOutText")}</p>
			{error && <FormError>{error}</FormError>}
			<DialogActions>
				<Button onPress={onDone}>{t("dialog.cancel")}</Button>
				<Button
					variant="danger"
					isPending={signOut.isPending}
					onPress={() => signOut.mutate()}
				>
					{t("browser.signOut")}
				</Button>
			</DialogActions>
		</div>
	);
}
