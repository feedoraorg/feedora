import { useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useState } from "react";
import { ApiError, api } from "../../lib/api";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { CheckIcon } from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { TextField } from "../../ui/TextField";
import { AuthPage, FormError } from "./AuthPage";
import styles from "./AuthPage.module.css";
import { brokenRules, PASSWORD_RULES } from "./passwordRules";
import { signedIn } from "./signIn";

/** First launch: the setup code from the log, then the account's username and
    password, with the password rules checked while typing. Then the first
    sources. */
export function SetupPage() {
	const queryClient = useQueryClient();
	const [code, setCode] = useState("");
	const [username, setUsername] = useState("");
	const [password, setPassword] = useState("");
	// Rules still broken show as an error once the form was sent.
	const [sent, setSent] = useState(false);
	const [pending, setPending] = useState(false);
	const [error, setError] = useState<ApiError | null>(null);
	const rules = useId();
	const broken = brokenRules(password, username);

	const submit = async (event: FormEvent<HTMLFormElement>) => {
		event.preventDefault();
		setSent(true);
		if (pending || broken.size > 0) return;
		setPending(true);
		setError(null);
		try {
			await api("post", "/api/auth/setup", {
				body: { code, username, password },
			});
		} catch (failure) {
			setPending(false);
			setError(
				failure instanceof ApiError
					? failure
					: new ApiError(0, "unknown", t("error.unknown")),
			);
			return;
		}
		// The first launch's "Add your first sources".
		signedIn(queryClient, "/");
	};

	return (
		<AuthPage title={t("view.setup")} intro={t("setup.intro")}>
			<form className={styles.form} onSubmit={submit}>
				<TextField
					label={t("setup.code")}
					description={t("setup.codeHelp")}
					value={code}
					onChange={setCode}
					autoComplete="off"
					spellCheck="false"
					autoFocus
					isRequired
				/>
				<TextField
					label={t("auth.username")}
					value={username}
					onChange={setUsername}
					autoComplete="username"
					spellCheck="false"
					isRequired
				/>
				<TextField
					label={t("auth.password")}
					type="password"
					value={password}
					onChange={setPassword}
					autoComplete="new-password"
					aria-describedby={rules}
					isInvalid={sent && broken.size > 0}
					errorMessage={t("error.password_rejected")}
				/>
				<ul id={rules} className={styles.rules}>
					{PASSWORD_RULES.map((rule) => {
						const met = !broken.has(rule);
						return (
							<li key={rule} data-met={met || undefined}>
								{met ? <CheckIcon /> : <span className={styles.open} />}
								{t(`setup.rule.${rule}`)}{" "}
								<span className={styles.hidden}>
									{t(met ? "setup.ruleMet" : "setup.ruleNotMet")}
								</span>
							</li>
						);
					})}
				</ul>
				{error && (
					<FormError>
						{error.message}
						{error.code === "account_exists" && (
							<>
								{" "}
								<Link href="/login">{t("setup.signIn")}</Link>
							</>
						)}
					</FormError>
				)}
				<Button type="submit" variant="primary" isPending={pending}>
					{t("setup.submit")}
				</Button>
			</form>
		</AuthPage>
	);
}
