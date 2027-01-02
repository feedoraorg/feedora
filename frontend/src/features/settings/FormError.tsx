// SPDX-License-Identifier: AGPL-3.0-only

import { ApiError } from "../../lib/api";
import { t } from "../../lib/i18n";
import { formatWait } from "../auth/signIn";
import styles from "./Settings.module.css";

/** The message of a failed request. */
export function messageOf(error: unknown, locale: string): string {
	if (!(error instanceof ApiError)) return t("error.unknown");
	if (error.code === "login_throttled") {
		return t("login.throttled", {
			wait: formatWait(error.retryAfter ?? 1, locale),
		});
	}
	return error.message;
}

export function FormError({ children }: { children: string }) {
	return (
		<p role="alert" className={styles.formError}>
			{children}
		</p>
	);
}
