import type { ReactNode } from "react";
import styles from "./AuthPage.module.css";

/** The page around sign-in and setup: the logo, a title and an intro. */
export function AuthPage({
	title,
	intro,
	children,
}: {
	title: string;
	intro?: string;
	children: ReactNode;
}) {
	return (
		<main className={styles.page}>
			<div className={styles.column}>
				<div className={styles.head}>
					<img src="/favicon.svg" alt="" width={48} height={48} />
					<h1 className={styles.title}>{title}</h1>
					{intro && <p className={styles.intro}>{intro}</p>}
				</div>
				{children}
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
