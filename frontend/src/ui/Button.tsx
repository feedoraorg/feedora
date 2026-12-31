// SPDX-License-Identifier: AGPL-3.0-only

import {
	createContext,
	type ReactNode,
	type Ref,
	useContext,
	useEffect,
	useRef,
} from "react";
import {
	Button as AriaButton,
	type ButtonProps as AriaButtonProps,
	Link as AriaLink,
} from "react-aria-components";
import styles from "./Button.module.css";

type Variant =
	"primary" | "secondary" | "danger" | "dangerOutline" | "quiet" | "link";

export type ButtonProps = Omit<AriaButtonProps, "className" | "style"> & {
	/** Primary for the main action of a view or dialog, danger for the button
	    that deletes, dangerOutline for one that only opens its confirmation,
	    quiet for an action among a navigation list's rows, link for a lesser
	    action set in text, away from the buttons. */
	variant?: Variant;
};

export function Button({
	variant = "secondary",
	isDisabled,
	...props
}: ButtonProps) {
	return (
		<AriaButton
			{...props}
			// Not false, which would undo the demo's (ControlsDisabled.tsx).
			isDisabled={isDisabled || undefined}
			className={`${styles.button} ${styles[variant]}`}
		/>
	);
}

/** A button that looks like its content, styled by the caller: text that
    also acts. */
export function PlainButton({
	className,
	...props
}: Omit<AriaButtonProps, "className" | "style"> & {
	className?: string;
	ref?: Ref<HTMLButtonElement>;
}) {
	return (
		<AriaButton {...props} className={`${styles.plain} ${className ?? ""}`} />
	);
}

/** A link that looks like a button and opens another page of the app,
    through its router, or with `isExternal` a page outside Feedora, in a
    new tab without referrer. */
export function LinkButton({
	href,
	variant = "secondary",
	isExternal,
	children,
}: {
	href: string;
	variant?: Variant;
	isExternal?: boolean;
	children: ReactNode;
}) {
	return (
		<AriaLink
			href={href}
			className={`${styles.button} ${styles[variant]}`}
			target={isExternal ? "_blank" : undefined}
			rel={isExternal ? "noopener noreferrer" : undefined}
		>
			{children}
		</AriaLink>
	);
}

/** Whether downloads are greyed out (ControlsDisabled.tsx). */
export const DownloadsDisabled = createContext(false);

/** A link that looks like a button and downloads its target, which the
    browser saves as it arrives, outside the app's router. */
export function DownloadButton({
	href,
	variant = "secondary",
	children,
}: {
	href: string;
	variant?: Variant;
	children: ReactNode;
}) {
	return (
		<AriaLink
			href={href}
			download
			isDisabled={useContext(DownloadsDisabled)}
			className={`${styles.button} ${styles[variant]}`}
		>
			{children}
		</AriaLink>
	);
}

/** A bookmarklet to drag to the bookmarks bar, which looks like a button.
    Pressing it here runs `onPress` instead of the code. */
export function BookmarkletButton({
	code,
	onPress,
	children,
}: {
	/** The `javascript:` URL. */
	code: string;
	onPress: () => void;
	children: ReactNode;
}) {
	const ref = useRef<HTMLAnchorElement>(null);
	// Set outside React, which refuses javascript: URLs in what it renders.
	useEffect(() => {
		ref.current?.setAttribute("href", code);
	}, [code]);
	return (
		<a
			ref={ref}
			// Replaced by `code` once rendered.
			href="/save"
			className={`${styles.button} ${styles.secondary}`}
			onClick={(event) => {
				event.preventDefault();
				onPress();
			}}
		>
			{children}
		</a>
	);
}
