import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useState } from "react";
import { useLocale } from "react-aria-components";
import { routeUrl } from "../../app/router";
import { ApiError, api } from "../../lib/api";
import type { Account } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button, DownloadButton } from "../../ui/Button";
import { Dialog, DialogActions, DialogTrigger } from "../../ui/Dialog";
import { TextField } from "../../ui/TextField";
import { showToast } from "../../ui/toasts";
import { PasswordRules } from "../auth/PasswordRules";
import { brokenRules } from "../auth/passwordPolicy";
import { formatWait } from "../auth/signIn";
import { PublishedFeeds } from "../published/PublishedFeeds";
import { isNetworkError } from "../status/status";
import { Group, Row } from "./Rows";
import styles from "./Settings.module.css";

const ACCOUNT_KEY = ["account"] as const;

/** Username, password, Download database, Sign out everywhere and the
    published feeds. */
export function AccountSection({ onSaved }: { onSaved: () => void }) {
	const account = useQuery({
		queryKey: ACCOUNT_KEY,
		queryFn: ({ signal }) => api("get", "/api/account", { signal }),
	});
	const username = account.data?.username;
	if (username === undefined) {
		return (
			account.isError && (
				<div className={styles.failed}>
					<p>{account.error.message}</p>
					<Button onPress={() => void account.refetch()}>
						{t("list.retry")}
					</Button>
				</div>
			)
		);
	}
	return (
		<>
			<AccountRows username={username} onSaved={onSaved} />
			<PublishedFeeds />
		</>
	);
}

function AccountRows({
	username,
	onSaved,
}: {
	username: string;
	onSaved: () => void;
}) {
	return (
		<Group>
			<Row
				label={t("auth.username")}
				help={t("account.usernameHelp", { username })}
			>
				{() => (
					<DialogTrigger>
						<Button>{t("account.changeUsername")}</Button>
						<Dialog title={t("account.changeUsername")}>
							{(close) => (
								<UsernameForm
									username={username}
									onDone={() => {
										close();
										onSaved();
									}}
									onCancel={close}
								/>
							)}
						</Dialog>
					</DialogTrigger>
				)}
			</Row>
			<Row label={t("auth.password")} help={t("account.passwordHelp")}>
				{() => (
					<DialogTrigger>
						<Button>{t("account.changePassword")}</Button>
						<Dialog title={t("account.changePassword")}>
							{(close) => (
								<PasswordForm
									username={username}
									onDone={() => {
										close();
										showToast(t("account.passwordChanged"));
									}}
									onCancel={close}
								/>
							)}
						</Dialog>
					</DialogTrigger>
				)}
			</Row>
			<Row label={t("account.database")} help={t("account.databaseHelp")}>
				{() => (
					<DownloadButton href="/api/database/download">
						{t("account.downloadDatabase")}
					</DownloadButton>
				)}
			</Row>
			<Row label={t("account.devices")}>
				{() => (
					<DialogTrigger>
						<Button variant="dangerOutline">
							{t("account.signOutEverywhere")}
						</Button>
						<Dialog
							title={t("account.signOutEverywhereTitle")}
							role="alertdialog"
						>
							{(close) => <SignOutEverywhere onCancel={close} />}
						</Dialog>
					</DialogTrigger>
				)}
			</Row>
		</Group>
	);
}

/** The message of a failed request, unless the connection banner shows it. */
export function messageOf(error: unknown, locale: string): string | null {
	if (isNetworkError(error)) return null;
	if (!(error instanceof ApiError)) return t("error.unknown");
	if (error.code === "login_throttled") {
		return t("login.throttled", {
			wait: formatWait(error.retryAfter ?? 1, locale),
		});
	}
	return error.message;
}

function UsernameForm({
	username,
	onDone,
	onCancel,
}: {
	username: string;
	onDone: () => void;
	onCancel: () => void;
}) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const [value, setValue] = useState(username);
	const [current, setCurrent] = useState("");
	const save = useMutation({
		mutationFn: () =>
			api("patch", "/api/account", {
				body: { username: value, current_password: current },
			}),
		networkMode: "always",
		onSuccess: (saved) => {
			queryClient.setQueryData<Account>(ACCOUNT_KEY, saved);
			onDone();
		},
	});
	const error = save.isError ? messageOf(save.error, locale) : null;
	const field = fieldOf(save.error);
	const submit = (event: FormEvent) => {
		event.preventDefault();
		if (!save.isPending) save.mutate();
	};
	return (
		<form className={styles.form} onSubmit={submit}>
			<TextField
				label={t("auth.username")}
				value={value}
				onChange={(value) => {
					setValue(value);
					// An invalid field would keep the form from being sent.
					save.reset();
				}}
				autoComplete="username"
				spellCheck="false"
				autoFocus
				isRequired
				isInvalid={field === "username"}
				errorMessage={(field === "username" && error) || undefined}
			/>
			<CurrentPassword
				value={current}
				onChange={(value) => {
					setCurrent(value);
					save.reset();
				}}
				error={(field === "password" && error) || null}
			/>
			{error && field === null && <FormError>{error}</FormError>}
			<DialogActions>
				<Button onPress={onCancel}>{t("dialog.cancel")}</Button>
				<Button type="submit" variant="primary" isPending={save.isPending}>
					{t("dialog.save")}
				</Button>
			</DialogActions>
		</form>
	);
}

/** The field a refusal is about, null for the whole form. */
function fieldOf(error: unknown): "username" | "password" | null {
	if (!(error instanceof ApiError)) return null;
	if (error.code === "password_wrong") return "password";
	return error.code.startsWith("username_") ? "username" : null;
}

export function CurrentPassword({
	value,
	onChange,
	error,
	autoFocus = false,
}: {
	value: string;
	onChange: (value: string) => void;
	error: string | null;
	autoFocus?: boolean;
}) {
	return (
		<TextField
			label={t("account.currentPassword")}
			type="password"
			value={value}
			onChange={onChange}
			autoComplete="current-password"
			autoFocus={autoFocus}
			isRequired
			isInvalid={error !== null}
			errorMessage={error ?? undefined}
		/>
	);
}

export function FormError({ children }: { children: string }) {
	return (
		<p role="alert" className={styles.formError}>
			{children}
		</p>
	);
}

/** The current password and a new one, its rules checked while typing. */
function PasswordForm({
	username,
	onDone,
	onCancel,
}: {
	username: string;
	onDone: () => void;
	onCancel: () => void;
}) {
	const { locale } = useLocale();
	const [current, setCurrent] = useState("");
	const [password, setPassword] = useState("");
	// Rules still broken show as an error once the form was sent.
	const [sent, setSent] = useState(false);
	const rules = useId();
	const broken = brokenRules(password, username);
	const save = useMutation({
		mutationFn: () =>
			api("post", "/api/account/password", {
				body: { current_password: current, new_password: password },
			}),
		networkMode: "always",
		onSuccess: onDone,
	});
	const error = save.isError ? messageOf(save.error, locale) : null;
	const field = fieldOf(save.error);
	const submit = (event: FormEvent) => {
		event.preventDefault();
		setSent(true);
		if (!save.isPending && broken.size === 0) save.mutate();
	};
	return (
		<form className={styles.form} onSubmit={submit}>
			<CurrentPassword
				value={current}
				onChange={(value) => {
					setCurrent(value);
					save.reset();
				}}
				error={(field === "password" && error) || null}
				autoFocus
			/>
			<TextField
				label={t("account.newPassword")}
				type="password"
				value={password}
				onChange={setPassword}
				autoComplete="new-password"
				aria-describedby={rules}
				isInvalid={sent && broken.size > 0}
				errorMessage={t("error.password_rejected")}
			/>
			<PasswordRules id={rules} broken={broken} />
			{error && field === null && <FormError>{error}</FormError>}
			<DialogActions>
				<Button onPress={onCancel}>{t("dialog.cancel")}</Button>
				<Button type="submit" variant="primary" isPending={save.isPending}>
					{t("account.changePassword")}
				</Button>
			</DialogActions>
		</form>
	);
}

/** Signs out every device; this one then opens sign-in, reloaded so that
    nothing loaded with the session stays. */
function SignOutEverywhere({ onCancel }: { onCancel: () => void }) {
	const signOut = useMutation({
		mutationFn: () => api("post", "/api/auth/logout-all"),
		networkMode: "always",
		onSuccess: () => location.assign(routeUrl({ view: "login", next: "/" })),
		onError: (error) => {
			if (!isNetworkError(error)) showToast(t("account.signOutFailed"));
		},
	});
	return (
		<>
			<p>{t("account.signOutEverywhereText")}</p>
			<DialogActions>
				<Button onPress={onCancel}>{t("dialog.cancel")}</Button>
				<Button
					variant="danger"
					isPending={signOut.isPending}
					onPress={() => signOut.mutate()}
				>
					{t("account.signOutEverywhere")}
				</Button>
			</DialogActions>
		</>
	);
}
