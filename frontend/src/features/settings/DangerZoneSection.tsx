// SPDX-License-Identifier: AGPL-3.0-only

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useLocale } from "react-aria-components";
import { routeUrl } from "../../app/router";
import { ApiError, api } from "../../lib/api";
import { plural, t } from "../../lib/i18n";
import { Button, DownloadButton } from "../../ui/Button";
import { DialogActions, DialogQuestion } from "../../ui/Dialog";
import { focusInvalid } from "../../ui/focusInvalid";
import { TextField } from "../../ui/TextField";
import { showToast } from "../../ui/toasts";
import { useStatus } from "../status/useStatus";
import { CurrentPassword } from "./AccountSection";
import { ConfirmForm, DangerRow } from "./ConfirmForm";
import { FormError, messageOf } from "./FormError";
import styles from "./Settings.module.css";
import { isResetConfirmed } from "./sections";

/** Reset learned preferences: the reading activity so far stops counting. */
export function ResetPreferencesRow() {
	return (
		<DangerRow
			label={t("preferences.title")}
			help={t("preferences.help")}
			action={t("preferences.reset")}
			question={t("preferences.confirmTitle")}
		>
			{(close) => <ResetPreferences onDone={close} />}
		</DangerRow>
	);
}

/** Erase ranking signals: every 👍 / 👎, reading time and AI-request mark. */
export function EraseSignalsRow() {
	return (
		<DangerRow
			label={t("signals.title")}
			help={t("signals.help")}
			action={t("signals.erase")}
			question={t("signals.confirmTitle")}
		>
			{(close) => <EraseSignals onDone={close} />}
		</DangerRow>
	);
}

/** Delete AI outputs: every summary, translation and chat. */
export function DeleteOutputsRow() {
	return (
		<DangerRow
			label={t("aiOutputs.title")}
			help={t("aiOutputs.help")}
			action={t("aiOutputs.delete")}
			question={t("aiOutputs.confirmTitle")}
		>
			{(close) => <DeleteOutputs onDone={close} />}
		</DangerRow>
	);
}

/** Reset Feedora: everything goes, back to the first launch. */
export function ResetFeedoraRow() {
	return (
		<DangerRow
			label={t("reset.title")}
			help={t("reset.help")}
			action={t("preferences.reset")}
			question={t("reset.confirmTitle")}
		>
			{(close) => <ResetForm onCancel={close} />}
		</DangerRow>
	);
}

/** Nothing is deleted: the reading activity recorded so far no longer
    counts. */
function ResetPreferences({ onDone }: { onDone: () => void }) {
	const reset = useMutation({
		mutationFn: () => api("post", "/api/settings/reset-preferences"),
		onSuccess: () => {
			onDone();
			showToast(t("preferences.done"));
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
			<DialogQuestion>{t("preferences.text")}</DialogQuestion>
		</ConfirmForm>
	);
}

/** How many articles lose a 👍/👎, a reading time or an AI-action mark, with
    Download database offered first, then Erase. Every query is refreshed after,
    so no article still shows its 👍/👎. */
function EraseSignals({ onDone }: { onDone: () => void }) {
	const queryClient = useQueryClient();
	const counts = useQuery({
		queryKey: ["ranking-signals"],
		queryFn: ({ signal }) =>
			api("get", "/api/settings/ranking-signals", { signal }),
		gcTime: 0,
	});
	const erase = useMutation({
		mutationFn: () => api("delete", "/api/settings/ranking-signals"),
		onSuccess: () => {
			onDone();
			showToast(t("signals.erased"));
			return queryClient.invalidateQueries();
		},
	});
	const data = counts.data;
	const none =
		data !== undefined && data.feedback + data.reading + data.ai_actions === 0;
	return (
		<ConfirmForm
			action={t("signals.erase")}
			error={erase.error ?? counts.error}
			isDisabled={data === undefined || none}
			isPending={erase.isPending}
			onCancel={onDone}
			onConfirm={() => erase.mutate()}
		>
			<DialogQuestion isLive>
				{data &&
					(none
						? t("signals.none")
						: t("signals.text", {
								feedback: plural("signals.feedback", data.feedback),
								reading: plural("signals.reading", data.reading),
								actions: plural("signals.actions", data.ai_actions),
							}))}
			</DialogQuestion>
			{data && !none && <DownloadFirst />}
		</ConfirmForm>
	);
}

/** How many summaries, translations and chats go, then Delete. Every query is refreshed
    after, so no article shows a summary or chat that is gone. */
function DeleteOutputs({ onDone }: { onDone: () => void }) {
	const queryClient = useQueryClient();
	const counts = useQuery({
		queryKey: ["ai-outputs"],
		queryFn: ({ signal }) => api("get", "/api/ai/outputs", { signal }),
		gcTime: 0,
	});
	const remove = useMutation({
		mutationFn: () => api("delete", "/api/ai/outputs"),
		onSuccess: () => {
			onDone();
			showToast(t("aiOutputs.deleted"));
			return queryClient.invalidateQueries();
		},
	});
	const data = counts.data;
	const none =
		data !== undefined && data.summaries + data.translations + data.chats === 0;
	return (
		<ConfirmForm
			action={t("aiOutputs.delete")}
			error={remove.error ?? counts.error}
			isDisabled={data === undefined || none}
			isPending={remove.isPending}
			onCancel={onDone}
			onConfirm={() => remove.mutate()}
		>
			<DialogQuestion isLive>
				{data &&
					(none
						? t("aiOutputs.none")
						: t("aiOutputs.text", {
								summaries: plural("aiOutputs.summaries", data.summaries),
								translations: plural(
									"aiOutputs.translations",
									data.translations,
								),
								chats: plural("aiOutputs.chats", data.chats),
							}))}
			</DialogQuestion>
		</ConfirmForm>
	);
}

/** Offers the database before what can't be undone. */
function DownloadFirst() {
	return (
		<>
			<p>{t("reset.downloadFirst")}</p>
			<div>
				<DownloadButton href="/api/database/download">
					{t("account.downloadDatabase")}
				</DownloadButton>
			</div>
		</>
	);
}

/** The password and the word "reset", with Download database offered first.
    Once reset, setup opens, reloaded so that nothing of the old data stays. */
function ResetForm({ onCancel }: { onCancel: () => void }) {
	const { locale } = useLocale();
	const browser = useStatus().data?.browser ?? "absent";
	const [password, setPassword] = useState("");
	const [word, setWord] = useState("");
	const reset = useMutation({
		mutationFn: () => api("post", "/api/reset", { body: { password } }),
		onSuccess: () => {
			forgetThisDevice();
			location.assign(routeUrl({ view: "setup" }));
		},
	});
	const error = reset.isError ? messageOf(reset.error, locale) : null;
	const wrongPassword =
		reset.error instanceof ApiError && reset.error.code === "password_wrong";
	const confirmed = isResetConfirmed(word);
	const submit = (event: FormEvent<HTMLFormElement>) => {
		event.preventDefault();
		const form = event.currentTarget;
		if (!reset.isPending && confirmed)
			reset.mutate(undefined, { onError: () => focusInvalid(form) });
	};
	return (
		<form className={styles.form} onSubmit={submit}>
			<DialogQuestion>
				{t("reset.text")}
				{browser !== "absent" &&
					` ${t(browser === "unreachable" ? "reset.browserLost" : "reset.browser")}`}
			</DialogQuestion>
			<DownloadFirst />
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
