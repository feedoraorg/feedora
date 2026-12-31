// SPDX-License-Identifier: AGPL-3.0-only

import { useEffect } from "react";
import { t } from "../../lib/i18n";
import { NextIcon, PreviousIcon } from "../player/icons";
import { useMediaSession } from "../player/mediaSession";
import type { Controls } from "../player/PlayerBar";
import { closePlayer, type Playing } from "../player/player";
import {
	pauseListening,
	resumeListening,
	startListening,
	stepListening,
	useListening,
} from "./listen";

/** Listen in the player bar (architecture §12): the previous and next
    paragraph and "Paragraph N of M" as the position, and the lock screen's
    play, pause and tracks. It starts each Listen pressed; a text that
    isn't on the page, or not rendered yet, closes it. */
export function useListenControls(
	playing: Extract<Playing, { kind: "listen" }>,
): Controls {
	const listening = useListening();
	const paused = listening?.paused ?? true;
	const index = listening?.index ?? 0;
	const total = listening?.total ?? 0;
	const { key, title, href, press } = playing;
	const toggle = paused ? resumeListening : pauseListening;

	// biome-ignore lint/correctness/useExhaustiveDependencies: each press reads again
	useEffect(() => {
		if (!startListening(key)) closePlayer();
	}, [key, press]);

	useMediaSession(title, {
		play: resumeListening,
		pause: pauseListening,
		previoustrack: () => stepListening(-1),
		nexttrack: () => stepListening(1),
	});
	// Speech has no media element: the lock screen learns the state here.
	useEffect(() => {
		if ("mediaSession" in navigator)
			navigator.mediaSession.playbackState = paused ? "paused" : "playing";
	}, [paused]);

	return {
		title,
		href,
		paused,
		onToggle: toggle,
		back: {
			label: t("listen.previous"),
			icon: <PreviousIcon />,
			onPress: () => stepListening(-1),
		},
		forward: {
			label: t("listen.next"),
			icon: <NextIcon />,
			onPress: () => stepListening(1),
		},
		problem: listening?.failed ? t("player.failed") : null,
		position: {
			label: t("listen.paragraph", { index: index + 1, total }),
			value: Math.min(index + 1, total),
			max: total,
		},
	};
}
