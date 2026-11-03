import type { ReactNode } from "react";
import { Link as AriaLink } from "react-aria-components";

export type LinkProps = {
	href: string;
	children: ReactNode;
	/** The caller's look: a link can be a whole row or card. */
	className?: string;
	/** Whether the link leads to the current page or item. */
	isCurrent?: boolean;
};

/** A link that navigates through the app's router; a middle or modified click
    opens a new tab as usual. */
export function Link({ href, children, className, isCurrent }: LinkProps) {
	return (
		<AriaLink
			href={href}
			className={className}
			aria-current={isCurrent ? "page" : undefined}
		>
			{children}
		</AriaLink>
	);
}
