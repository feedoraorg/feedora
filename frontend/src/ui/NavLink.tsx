import type { ReactNode } from "react";
import { Button, Link } from "react-aria-components";
import styles from "./NavLink.module.css";

export type NavLinkProps = {
	href: string;
	icon: ReactNode;
	/** The name, and any state shown after it. */
	children: ReactNode;
	/** Shown at the end when above 0. */
	count?: number;
	/** Whether the link leads to the current page. */
	isCurrent?: boolean;
	onPress?: () => void;
};

/** A row of a navigation list: icon, name and count. It navigates through the
    app's router, and a middle or modified click opens a new tab as usual. */
export function NavLink({
	href,
	icon,
	children,
	count = 0,
	isCurrent = false,
	onPress,
}: NavLinkProps) {
	return (
		<Link
			href={href}
			onPress={onPress}
			aria-current={isCurrent ? "page" : undefined}
			className={styles.link}
		>
			{icon}
			<span className={styles.name}>{children}</span>
			{count > 0 && <span className={styles.count}>{count}</span>}
		</Link>
	);
}

export type NavButtonProps = {
	icon: ReactNode;
	children: ReactNode;
	/** Shown at the end when above 0. */
	count?: number;
	onPress?: () => void;
};

/** A row of a navigation list that opens something in place, such as a
    dialog, instead of a page. */
export function NavButton({
	icon,
	children,
	count = 0,
	onPress,
}: NavButtonProps) {
	return (
		<Button onPress={onPress} className={styles.link}>
			{icon}
			<span className={styles.name}>{children}</span>
			{count > 0 && <span className={styles.count}>{count}</span>}
		</Button>
	);
}
