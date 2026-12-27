// SPDX-License-Identifier: AGPL-3.0-only

import { type ReactNode, useState } from "react";
import { t } from "../../lib/i18n";
import { Link } from "../../ui/Link";
import { DOCS_URL } from "../system/about";
import styles from "./AuthPage.module.css";
import { refusesSessionCookie } from "./signIn";

/** The page around sign-in and setup: the logo, a title and an intro. Where
    the browser would refuse the session cookie, what to do instead of a form
    that can't work. */
export function AuthPage({
	title,
	intro,
	children,
}: {
	title: string;
	intro?: string;
	children: ReactNode;
}) {
	const [isRefused] = useState(refusesSessionCookie);
	return (
		<main className={styles.page}>
			<div className={styles.column}>
				<div className={styles.head}>
					<img src="/favicon.svg" alt="" width={48} height={48} />
					<h1 className={styles.title}>{title}</h1>
					{intro && !isRefused && <p className={styles.intro}>{intro}</p>}
				</div>
				{isRefused ? <NeedsHttps /> : children}
			</div>
		</main>
	);
}

/** A refusal under the form, read out as it appears. */
export function FormError({ children }: { children: ReactNode }) {
	return (
		<p role="alert" className={styles.error}>
			{children}
		</p>
	);
}

function NeedsHttps() {
	const port = location.port && `:${location.port}`;
	return (
		<div className={styles.needsHttps}>
			<p>{t("auth.needsHttps")}</p>
			<p>{t("auth.onThisMachine", { address: `http://localhost${port}` })}</p>
			<Link href={`${DOCS_URL}reverse-proxy/`} isExternal>
				{t("auth.httpsGuide")}
			</Link>
		</div>
	);
}
