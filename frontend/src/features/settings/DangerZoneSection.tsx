import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useLocale } from "react-aria-components";
import { routeUrl } from "../../app/router";
import { ApiError, api } from "../../lib/api";
import { plural, t } from "../../lib/i18n";
import { Button, DownloadButton } from "../../ui/Button";
import { Dialog, DialogActions, DialogTrigger } from "../../ui/Dialog";
import { TextField } from "../../ui/TextField";
import { showToast } from "../../ui/toasts";
import { CurrentPassword, FormError, messageOf } from "./AccountSection";
import { Group, Row } from "./Rows";
import styles from "./Settings.module.css";
import { isResetConfirmed } from "./sections";

/** Reset learned preferences, Delete AI outputs and Reset Feedora. */
export function DangerZoneSection() {
	return (
		<Group>
			<Row label={t("preferences.title")} help={t("preferences.help")}>
				{() => (
					<DialogTrigger>
						<Button variant="danger">{t("preferences.title")}</Button>
						<Dialog title={t("preferences.confirmTitle")} role="alertdialog">
							{(close) => <ResetPreferences onDone={close} />}
						</Dialog>
					</DialogTrigger>
				)}
			</Row>
			<Row label={t("aiOutputs.title")} help={t("aiOutputs.help")}>
				{() => (
					<DialogTrigger>
						<Button variant="danger">{t("aiOutputs.title")}</Button>
						<Dialog title={t("aiOutputs.confirmTitle")} role="alertdialog">
							{(close) => <DeleteOutputs onDone={close} />}
						</Dialog>
					</DialogTrigger>
				)}
			</Row>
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

/** What goes and what stays, then Reset. Nothing is deleted: the reading
    activity recorded so far no longer counts. */
function ResetPreferences({ onDone }: { onDone: () => void }) {
	const { locale } = useLocale();
	const reset = useMutation({
		mutationFn: () => api("post", "/api/settings/reset-preferences"),
		networkMode: "always",
		onSuccess: () => {
			onDone();
			showToast(t("preferences.done"));
		},
	});
	const error = reset.isError ? messageOf(reset.error, locale) : null;
	return (
		<div className={styles.form}>
			<p>{t("preferences.text")}</p>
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

/** How many summaries and chats go, then Delete. Every query is refreshed
    after, so no article shows a summary or chat that is gone. */
function DeleteOutputs({ onDone }: { onDone: () => void }) {
	const { locale } = useLocale();
	const queryClient = useQueryClient();
	const counts = useQuery({
		queryKey: ["ai-outputs"],
		queryFn: ({ signal }) => api("get", "/api/ai/outputs", { signal }),
		gcTime: 0,
	});
	const remove = useMutation({
		mutationFn: () => api("delete", "/api/ai/outputs"),
		networkMode: "always",
		onSuccess: () => {
			onDone();
			showToast(t("aiOutputs.deleted"));
			return queryClient.invalidateQueries();
		},
	});
	const data = counts.data;
	const none = data !== undefined && data.summaries + data.chats === 0;
	const error = remove.isError
		? messageOf(remove.error, locale)
		: counts.isError
			? messageOf(counts.error, locale)
			: null;
	return (
		<div className={styles.form}>
			{data && (
				<p>
					{none
						? t("aiOutputs.none")
						: t("aiOutputs.text", {
								summaries: plural("aiOutputs.summaries", data.summaries),
								chats: plural("aiOutputs.chats", data.chats),
							})}
				</p>
			)}
			{error && <FormError>{error}</FormError>}
			<DialogActions>
				<Button onPress={onDone}>{t("dialog.cancel")}</Button>
				<Button
					variant="danger"
					isDisabled={data === undefined || none}
					isPending={remove.isPending}
					onPress={() => remove.mutate()}
				>
					{t("aiOutputs.delete")}
				</Button>
			</DialogActions>
		</div>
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
