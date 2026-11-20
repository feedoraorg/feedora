// Lucide icons (see ui/icons/icons.tsx), here so that only the player's
// chunk holds them.
import { Svg } from "../../ui/icons/icons";

export function PlayIcon() {
	return (
		<Svg>
			<path d="M5 5a2 2 0 0 1 3.008-1.728l11.997 6.998a2 2 0 0 1 .003 3.458l-12 7A2 2 0 0 1 5 19z" />
		</Svg>
	);
}

export function PauseBarsIcon() {
	return (
		<Svg>
			<rect x="14" y="3" width="5" height="18" rx="1" />
			<rect x="5" y="3" width="5" height="18" rx="1" />
		</Svg>
	);
}

/** Back 15 s: Lucide's rotate-ccw. */
export function BackIcon() {
	return (
		<Svg>
			<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
			<path d="M3 3v5h5" />
		</Svg>
	);
}

/** Forward 15 s: Lucide's rotate-cw. */
export function ForwardIcon() {
	return (
		<Svg>
			<path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8" />
			<path d="M21 3v5h-5" />
		</Svg>
	);
}

/** Previous paragraph: Lucide's skip-back. */
export function PreviousIcon() {
	return (
		<Svg>
			<path d="M17.971 4.285A2 2 0 0 1 21 6v12a2 2 0 0 1-3.029 1.715l-9.997-5.998a2 2 0 0 1-.003-3.432z" />
			<path d="M3 20V4" />
		</Svg>
	);
}

/** Next paragraph: Lucide's skip-forward. */
export function NextIcon() {
	return (
		<Svg>
			<path d="M21 4v16" />
			<path d="M6.029 4.285A2 2 0 0 0 3 6v12a2 2 0 0 0 3.029 1.715l9.997-5.998a2 2 0 0 0 .003-3.432z" />
		</Svg>
	);
}
