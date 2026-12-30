// SPDX-License-Identifier: AGPL-3.0-only

import { useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useEffect, useState } from "react";
import { useLocale } from "react-aria-components";
import { navigate } from "../../app/router";
import { ApiError, api } from "../../lib/api";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Link } from "../../ui/Link";
import { TextField } from "../../ui/TextField";
import { DOCS_URL } from "../system/about";
import { AuthPage, FormError } from "./AuthPage";
import styles from "./AuthPage.module.css";
import { formatWait, signedIn } from "./signIn";

// The demo's sign-in is public (demo-functions/gate.ts): it comes filled in.
const FILLED_IN = import.meta.env.MODE === "demo" ? "demo" : "";

/** Username and password; once signed in, `next` opens. */
export function LoginPage({ next }: { next: string }) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const [username, setUsername] = useState(FILLED_IN);
	const [password, setPassword] = useState(FILLED_IN);
	const [pending, setPending] = useState(false);
	const [error, setError] = useState<string | null>(null);
	// While the server makes attempts wait, Sign in waits too.
	const [waitUntil, setWaitUntil] = useState(0);

	useEffect(() => {
		if (!waitUntil) return;
		const timer = setTimeout(() => {
			setWaitUntil(0);
			setError(null);
		}, waitUntil - Date.now());
		return () => clearTimeout(timer);
	}, [waitUntil]);

	const submit = async (event: FormEvent<HTMLFormElement>) => {
		event.preventDefault();
		if (pending || waitUntil) return;
		setPending(true);
		setError(null);
		try {
			await api("post", "/api/auth/login", { body: { username, password } });
		} catch (failure) {
			setPending(false);
			if (!(failure instanceof ApiError)) {
				setError(t("error.unknown"));
			} else if (failure.code === "login_throttled") {
				const wait = failure.retryAfter ?? 1;
				setWaitUntil(Date.now() + wait * 1000);
				setError(t("login.throttled", { wait: formatWait(wait, locale) }));
			} else if (failure.code === "setup_required") {
				navigate({ view: "setup" }, { replace: true });
			} else {
				setError(failure.message);
			}
			return;
		}
		signedIn(queryClient, next);
	};

	return (
		<AuthPage title={t("view.login")}>
			<form className={styles.form} onSubmit={submit}>
				<TextField
					label={t("auth.username")}
					value={username}
					onChange={setUsername}
					autoComplete="username"
					spellCheck="false"
					autoFocus
					isRequired
				/>
				<TextField
					label={t("auth.password")}
					type="password"
					value={password}
					onChange={setPassword}
					autoComplete="current-password"
					isRequired
				/>
				{error && <FormError>{error}</FormError>}
				{error && (
					<Link href={`${DOCS_URL}forgotten-password/`} isExternal>
						{t("login.forgotten")}
					</Link>
				)}
				<Button
					type="submit"
					variant="primary"
					isPending={pending}
					isDisabled={waitUntil > 0}
				>
					{t("login.submit")}
				</Button>
			</form>
		</AuthPage>
	);
}
