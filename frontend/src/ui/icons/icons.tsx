// SPDX-License-Identifier: AGPL-3.0-only AND ISC

// Icons copied from Lucide (https://lucide.dev, ISC license, notice in
// LICENSE next to this file), drawn with currentColor and hidden from
// assistive technology: the control around an icon carries the name.
import type { ReactNode } from "react";
import styles from "./Icon.module.css";

/** An icon; `mirrored` for one that points a way, which flips right to left. */
export function Svg({
	children,
	mirrored,
}: {
	children: ReactNode;
	mirrored?: boolean;
}) {
	return (
		<svg
			className={mirrored ? `${styles.icon} ${styles.mirrored}` : styles.icon}
			viewBox="0 0 24 24"
			aria-hidden="true"
			focusable="false"
		>
			{children}
		</svg>
	);
}

export function CheckIcon() {
	return (
		<Svg>
			<path d="M20 6 9 17l-5-5" />
		</Svg>
	);
}

export function ChevronDownIcon() {
	return (
		<Svg>
			<path d="m6 9 6 6 6-6" />
		</Svg>
	);
}

export function CheckCheckIcon() {
	return (
		<Svg>
			<path d="M18 6 7 17l-5-5" />
			<path d="m22 10-7.5 7.5L13 16" />
		</Svg>
	);
}

export function ChevronUpIcon() {
	return (
		<Svg>
			<path d="m18 15-6-6-6 6" />
		</Svg>
	);
}

export function NewestFirstIcon() {
	return (
		<Svg>
			<path d="m3 16 4 4 4-4" />
			<path d="M7 20V4" />
			<path d="M11 4h10" />
			<path d="M11 8h7" />
			<path d="M11 12h4" />
		</Svg>
	);
}

export function TrendingUpIcon() {
	return (
		<Svg>
			<path d="M16 7h6v6" />
			<path d="m22 7-8.5 8.5-5-5L2 17" />
		</Svg>
	);
}

export function OldestFirstIcon() {
	return (
		<Svg>
			<path d="m3 8 4-4 4 4" />
			<path d="M7 4v16" />
			<path d="M11 12h4" />
			<path d="M11 16h7" />
			<path d="M11 20h10" />
		</Svg>
	);
}

export function ArrowLeftIcon() {
	return (
		<Svg mirrored>
			<path d="m12 19-7-7 7-7" />
			<path d="M19 12H5" />
		</Svg>
	);
}

export function EllipsisIcon() {
	return (
		<Svg>
			<circle cx="12" cy="12" r="1" />
			<circle cx="19" cy="12" r="1" />
			<circle cx="5" cy="12" r="1" />
		</Svg>
	);
}

export function XIcon() {
	return (
		<Svg>
			<path d="M18 6 6 18" />
			<path d="m6 6 12 12" />
		</Svg>
	);
}

export function PlusIcon() {
	return (
		<Svg>
			<path d="M5 12h14" />
			<path d="M12 5v14" />
		</Svg>
	);
}

export function MinusIcon() {
	return (
		<Svg>
			<path d="M5 12h14" />
		</Svg>
	);
}

export function PanelLeftIcon() {
	return (
		<Svg mirrored>
			<rect width="18" height="18" x="3" y="3" rx="2" />
			<path d="M9 3v18" />
		</Svg>
	);
}

export function MaximizeIcon() {
	return (
		<Svg>
			<path d="M15 3h6v6" />
			<path d="m21 3-7 7" />
			<path d="m3 21 7-7" />
			<path d="M9 21H3v-6" />
		</Svg>
	);
}

export function MinimizeIcon() {
	return (
		<Svg>
			<path d="m14 10 7-7" />
			<path d="M20 10h-6V4" />
			<path d="m3 21 7-7" />
			<path d="M4 14h6v6" />
		</Svg>
	);
}

export function SearchIcon() {
	return (
		<Svg>
			<circle cx="11" cy="11" r="8" />
			<path d="m21 21-4.3-4.3" />
		</Svg>
	);
}

export function TagIcon() {
	return (
		<Svg>
			<path d="M12.586 2.586A2 2 0 0 0 11.172 2H4a2 2 0 0 0-2 2v7.172a2 2 0 0 0 .586 1.414l8.704 8.704a2.426 2.426 0 0 0 3.42 0l6.58-6.58a2.426 2.426 0 0 0 0-3.42z" />
			<circle cx="7.5" cy="7.5" r=".5" fill="currentColor" />
		</Svg>
	);
}

export function InboxIcon() {
	return (
		<Svg>
			<polyline points="22 12 16 12 14 15 10 15 8 12 2 12" />
			<path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z" />
		</Svg>
	);
}

export function GlobeIcon() {
	return (
		<Svg>
			<circle cx="12" cy="12" r="10" />
			<path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20" />
			<path d="M2 12h20" />
		</Svg>
	);
}

export function FlameIcon() {
	return (
		<Svg>
			<path d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.072-2.143-.224-4.054 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.153.433-2.294 1-3a2.5 2.5 0 0 0 2.5 2.5z" />
		</Svg>
	);
}

export function SunIcon() {
	return (
		<Svg>
			<circle cx="12" cy="12" r="4" />
			<path d="M12 2v2" />
			<path d="M12 20v2" />
			<path d="m4.93 4.93 1.41 1.41" />
			<path d="m17.66 17.66 1.41 1.41" />
			<path d="M2 12h2" />
			<path d="M20 12h2" />
			<path d="m6.34 17.66-1.41 1.41" />
			<path d="m19.07 4.93-1.41 1.41" />
		</Svg>
	);
}

export function StarIcon() {
	return (
		<Svg>
			<path d="M11.525 2.295a.53.53 0 0 1 .95 0l2.31 4.679a2.123 2.123 0 0 0 1.595 1.16l5.166.756a.53.53 0 0 1 .294.904l-3.736 3.638a2.123 2.123 0 0 0-.611 1.878l.882 5.14a.53.53 0 0 1-.771.56l-4.618-2.428a2.122 2.122 0 0 0-1.973 0L6.396 21.01a.53.53 0 0 1-.77-.56l.881-5.139a2.122 2.122 0 0 0-.611-1.879L2.16 9.795a.53.53 0 0 1 .294-.906l5.165-.755a2.122 2.122 0 0 0 1.597-1.16z" />
		</Svg>
	);
}

export function HighlighterIcon() {
	return (
		<Svg>
			<path d="m9 11-6 6v3h9l3-3" />
			<path d="m22 12-4.6 4.6a2 2 0 0 1-2.8 0l-5.2-5.2a2 2 0 0 1 0-2.8L14 4" />
		</Svg>
	);
}

export function NewspaperIcon() {
	return (
		<Svg>
			<path d="M15 18h-5" />
			<path d="M18 14h-8" />
			<path d="M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-4 0v-9a2 2 0 0 1 2-2h2" />
			<rect width="8" height="4" x="10" y="6" rx="1" />
		</Svg>
	);
}

export function SettingsIcon() {
	return (
		<Svg>
			<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z" />
			<circle cx="12" cy="12" r="3" />
		</Svg>
	);
}

export function PaletteIcon() {
	return (
		<Svg>
			<path d="M12 22a1 1 0 0 1 0-20 10 9 0 0 1 10 9 5 5 0 0 1-5 5h-2.25a1.75 1.75 0 0 0-1.4 2.8l.3.4a1.75 1.75 0 0 1-1.4 2.8z" />
			<circle cx="13.5" cy="6.5" r=".5" fill="currentColor" />
			<circle cx="17.5" cy="10.5" r=".5" fill="currentColor" />
			<circle cx="6.5" cy="12.5" r=".5" fill="currentColor" />
			<circle cx="8.5" cy="7.5" r=".5" fill="currentColor" />
		</Svg>
	);
}

export function DatabaseIcon() {
	return (
		<Svg>
			<ellipse cx="12" cy="5" rx="9" ry="3" />
			<path d="M3 5v14a9 3 0 0 0 18 0V5" />
			<path d="M3 12a9 3 0 0 0 18 0" />
		</Svg>
	);
}

export function MessageIcon() {
	return (
		<Svg>
			<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z" />
		</Svg>
	);
}

export function SparklesIcon() {
	return (
		<Svg>
			<path d="M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z" />
			<path d="M20 3v4" />
			<path d="M22 5h-4" />
			<path d="M4 17v2" />
			<path d="M5 18H3" />
		</Svg>
	);
}

export function UserIcon() {
	return (
		<Svg>
			<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2" />
			<circle cx="12" cy="7" r="4" />
		</Svg>
	);
}

export function ActivityIcon() {
	return (
		<Svg>
			<path d="M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2" />
		</Svg>
	);
}

export function RssIcon() {
	return (
		<Svg>
			<path d="M4 11a9 9 0 0 1 9 9" />
			<path d="M4 4a16 16 0 0 1 16 16" />
			<circle cx="5" cy="19" r="1" />
		</Svg>
	);
}

export function BookmarkIcon() {
	return (
		<Svg>
			<path d="m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16z" />
		</Svg>
	);
}

export function MailIcon() {
	return (
		<Svg>
			<path d="m22 7-8.991 5.727a2 2 0 0 1-2.009 0L2 7" />
			<rect x="2" y="4" width="20" height="16" rx="2" />
		</Svg>
	);
}

/** Not from Lucide: a Y in a square, for Hacker News sources. */
export function HackerNewsIcon() {
	return (
		<Svg>
			<rect width="18" height="18" x="3" y="3" rx="2" />
			<path d="m8 7 4 5 4-5" />
			<path d="M12 12v5" />
		</Svg>
	);
}

/** Lucide's `youtube`. */
export function YouTubeIcon() {
	return (
		<Svg>
			<path d="M2.5 17a24.12 24.12 0 0 1 0-10 2 2 0 0 1 1.4-1.4 49.56 49.56 0 0 1 16.2 0A2 2 0 0 1 21.5 7a24.12 24.12 0 0 1 0 10 2 2 0 0 1-1.4 1.4 49.55 49.55 0 0 1-16.2 0A2 2 0 0 1 2.5 17" />
			<path d="m10 15 5-3-5-3z" />
		</Svg>
	);
}

/** X's logo, after Tabler's `brand-x` (MIT): no Lucide icon draws it. */
export function XLogoIcon() {
	return (
		<Svg>
			<path d="M4 4l11.733 16h4.267l-11.733-16z" />
			<path d="M4 20l6.768-6.768m2.46-2.46L20 4" />
		</Svg>
	);
}

/** Facebook's logo, after Tabler's `brand-facebook` (MIT): no Lucide icon
 * draws it. */
export function FacebookIcon() {
	return (
		<Svg>
			<path d="M7 10v4h3v7h4v-7h3l1-4h-4v-2a1 1 0 0 1 1-1h3v-4h-3a5 5 0 0 0-5 5v2h-3" />
		</Svg>
	);
}

export function AlertIcon() {
	return (
		<Svg>
			<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3" />
			<path d="M12 9v4" />
			<path d="M12 17h.01" />
		</Svg>
	);
}

export function SlidersIcon() {
	return (
		<Svg>
			<path d="M21 4h-7" />
			<path d="M10 4H3" />
			<path d="M21 12h-9" />
			<path d="M8 12H3" />
			<path d="M21 20h-5" />
			<path d="M12 20H3" />
			<path d="M14 2v4" />
			<path d="M8 10v4" />
			<path d="M16 18v4" />
		</Svg>
	);
}

export function PauseIcon() {
	return (
		<Svg>
			<circle cx="12" cy="12" r="10" />
			<path d="M10 15V9" />
			<path d="M14 15V9" />
		</Svg>
	);
}

export function EyeOffIcon() {
	return (
		<Svg>
			<path d="M10.73 5.08A10.4 10.4 0 0 1 12 5c7 0 10 7 10 7a13.2 13.2 0 0 1-1.67 2.68" />
			<path d="M6.61 6.61A13.5 13.5 0 0 0 2 12s3 7 10 7a9.7 9.7 0 0 0 5.39-1.61" />
			<path d="M9.88 9.88a3 3 0 1 0 4.24 4.24" />
			<path d="m2 2 20 20" />
		</Svg>
	);
}

export function BanIcon() {
	return (
		<Svg>
			<circle cx="12" cy="12" r="10" />
			<path d="m4.9 4.9 14.2 14.2" />
		</Svg>
	);
}

export function ThumbsUpIcon() {
	return (
		<Svg>
			<path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z" />
			<path d="M7 10v12" />
		</Svg>
	);
}

export function ThumbsDownIcon() {
	return (
		<Svg>
			<path d="M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z" />
			<path d="M17 14V2" />
		</Svg>
	);
}

export function ExternalLinkIcon() {
	return (
		<Svg>
			<path d="M15 3h6v6" />
			<path d="M10 14 21 3" />
			<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
		</Svg>
	);
}

export function CloudOffIcon() {
	return (
		<Svg>
			<path d="m2 2 20 20" />
			<path d="M5.782 5.782A7 7 0 0 0 9 19h8.5a4.5 4.5 0 0 0 1.307-.193" />
			<path d="M21.532 16.5A4.5 4.5 0 0 0 17.5 10h-1.79A7.008 7.008 0 0 0 10 5.07" />
		</Svg>
	);
}

export function RefreshIcon() {
	return (
		<Svg>
			<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8" />
			<path d="M21 3v5h-5" />
			<path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16" />
			<path d="M8 16H3v5" />
		</Svg>
	);
}

export function KeyboardIcon() {
	return (
		<Svg>
			<path d="M10 8h.01" />
			<path d="M12 12h.01" />
			<path d="M14 8h.01" />
			<path d="M16 12h.01" />
			<path d="M18 8h.01" />
			<path d="M6 8h.01" />
			<path d="M7 16h10" />
			<path d="M8 12h.01" />
			<rect width="20" height="16" x="2" y="4" rx="2" />
		</Svg>
	);
}

export function CopyIcon() {
	return (
		<Svg>
			<rect width="14" height="14" x="8" y="8" rx="2" ry="2" />
			<path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2" />
		</Svg>
	);
}

export function PencilIcon() {
	return (
		<Svg>
			<path d="M21.17 6.81a1 1 0 0 0-3.98-3.99L3.84 16.17a2 2 0 0 0-.5.83l-1.32 4.35a.5.5 0 0 0 .62.62l4.35-1.32a2 2 0 0 0 .83-.5z" />
			<path d="m15 5 4 4" />
		</Svg>
	);
}

export function TrashIcon() {
	return (
		<Svg>
			<path d="M3 6h18" />
			<path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6" />
			<path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2" />
		</Svg>
	);
}

export function UnlinkIcon() {
	return (
		<Svg>
			<path d="m18.84 12.25 1.72-1.71a5 5 0 0 0-7.07-7.07l-1.72 1.71" />
			<path d="m5.17 11.75-1.71 1.71a5 5 0 0 0 7.07 7.07l1.71-1.71" />
			<path d="M8 2v3M2 8h3M16 19v3M19 16h3" />
		</Svg>
	);
}

export function HeadphonesIcon() {
	return (
		<Svg>
			<path d="M3 14h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-7a9 9 0 0 1 18 0v7a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3" />
		</Svg>
	);
}

export function BasketIcon() {
	return (
		<Svg>
			<path d="m15 11-1 9" />
			<path d="m19 11-4-7" />
			<path d="M2 11h20" />
			<path d="m3.5 11 1.6 7.4a2 2 0 0 0 2 1.6h9.8a2 2 0 0 0 2-1.6l1.7-7.4" />
			<path d="M4.5 15.5h15" />
			<path d="m5 11 4-7" />
			<path d="m9 11 1 9" />
		</Svg>
	);
}

export function FolderIcon() {
	return (
		<Svg>
			<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z" />
		</Svg>
	);
}

export function ChevronRightIcon() {
	return (
		<Svg mirrored>
			<path d="m9 18 6-6-6-6" />
		</Svg>
	);
}

export function LanguagesIcon() {
	return (
		<Svg>
			<path d="m5 8 6 6" />
			<path d="m4 14 6-6 2-3" />
			<path d="M2 5h12" />
			<path d="M7 2h1" />
			<path d="m22 22-5-10-5 10" />
			<path d="M14 18h6" />
		</Svg>
	);
}

export function LockIcon() {
	return (
		<Svg>
			<rect width="18" height="11" x="3" y="11" rx="2" ry="2" />
			<path d="M7 11V7a5 5 0 0 1 10 0v4" />
		</Svg>
	);
}

export function FileTextIcon() {
	return (
		<Svg>
			<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z" />
			<path d="M14 2v4a2 2 0 0 0 2 2h4" />
			<path d="M10 9H8" />
			<path d="M16 13H8" />
			<path d="M16 17H8" />
		</Svg>
	);
}

export function ClockIcon() {
	return (
		<Svg>
			<circle cx="12" cy="12" r="10" />
			<path d="M12 6v6l4 2" />
		</Svg>
	);
}

export function LayersIcon() {
	return (
		<Svg>
			<path d="M12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z" />
			<path d="M2 12a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 12" />
			<path d="M2 17a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 17" />
		</Svg>
	);
}
