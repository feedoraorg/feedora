import type { ComponentProps, ReactNode } from "react";
import { Link as AriaLink } from "react-aria-components";

export type LinkProps = {
	href: string;
	children: ReactNode;
	/** The caller's look: a link can be a whole row or card. */
	className?: string;
	/** Whether the link leads to the current page or item. */
	isCurrent?: boolean;
	/** A page outside Feedora: it opens in a new tab, without referrer. */
	isExternal?: boolean;
	/** The accessible name, when the text needs context the eye gets from
	    around it. */
	label?: string;
	/** How the app's router opens it (UiProvider's `navigate`). */
	routerOptions?: ComponentProps<typeof AriaLink>["routerOptions"];
};

/** A link that navigates through the app's router; a middle or modified click
    opens a new tab as usual. */
export function Link({
	href,
	children,
	className,
	isCurrent,
	isExternal,
	label,
	routerOptions,
}: LinkProps) {
	return (
		<AriaLink
			href={href}
			routerOptions={routerOptions}
			className={className}
			aria-label={label}
			aria-current={isCurrent ? "page" : undefined}
			target={isExternal ? "_blank" : undefined}
			rel={isExternal ? "noopener noreferrer" : undefined}
		>
			{children}
		</AriaLink>
	);
}
