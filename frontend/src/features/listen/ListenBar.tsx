import { useEffect, useState } from "react";
import { t } from "../../lib/i18n";
import { IconButton } from "../../ui/IconButton";
import { XIcon } from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import {
	NextIcon,
	PauseBarsIcon,
	PlayIcon,
	PreviousIcon,
} from "../player/icons";
import styles from "../player/PlayerBar.module.css";
import { closePlayer, type Playing } from "../player/player";
import { SpeedMenu } from "../player/SpeedMenu";
import {
	pauseListening,
	readListenRate,
	resumeListening,
	setListenRate,
	startListening,
	stepListening,
	useListening,
} from "./listen";

/** Listen in the player bar (architecture §12): play/pause, the previous
    and next paragraph, speed, the text's title and close. It starts each
    Listen pressed; a text that isn't on the page, or not rendered yet,
    closes it. */
export function ListenBar({
	playing,
}: {
	playing: Extract<Playing, { kind: "listen" }>;
}) {
	const listening = useListening();
	const [rate, setRate] = useState(readListenRate);
	const paused = listening?.paused ?? true;
	const index = listening?.index ?? 0;
	const total = listening?.total ?? 0;
	const { key, title, press } = playing;
	const toggle = paused ? resumeListening : pauseListening;

	// biome-ignore lint/correctness/useExhaustiveDependencies: each press reads again
	useEffect(() => {
		if (!startListening(key)) closePlayer();
	}, [key, press]);

	// The lock screen's and the headset's controls, where the browser has
	// them for speech.
	useEffect(() => {
		if (!("mediaSession" in navigator)) return;
		const session = navigator.mediaSession;
		session.metadata = new MediaMetadata({ title, artist: "Feedora" });
		const handlers: [MediaSessionAction, MediaSessionActionHandler][] = [
			["play", resumeListening],
			["pause", pauseListening],
			["previoustrack", () => stepListening(-1)],
			["nexttrack", () => stepListening(1)],
		];
		for (const [action, handler] of handlers) {
			try {
				session.setActionHandler(action, handler);
			} catch {}
		}
		return () => {
			session.metadata = null;
			for (const [action] of handlers) {
				try {
					session.setActionHandler(action, null);
				} catch {}
			}
		};
	}, [title]);
	// Speech has no media element: the lock screen learns the state here.
	useEffect(() => {
		if ("mediaSession" in navigator)
			navigator.mediaSession.playbackState = paused ? "paused" : "playing";
	}, [paused]);

	return (
		<section className={styles.bar} aria-label={t("player.label")}>
			<div className={styles.top}>
				<Link href={playing.href} className={styles.title}>
					{title}
				</Link>
				<span className={styles.time}>
					{t("listen.paragraph", { index: index + 1, total })}
				</span>
			</div>
			<div className={styles.controls}>
				<IconButton
					label={t(paused ? "player.play" : "player.pause")}
					icon={paused ? <PlayIcon /> : <PauseBarsIcon />}
					onPress={toggle}
				/>
				<IconButton
					label={t("listen.previous")}
					icon={<PreviousIcon />}
					onPress={() => stepListening(-1)}
				/>
				<IconButton
					label={t("listen.next")}
					icon={<NextIcon />}
					onPress={() => stepListening(1)}
				/>
				<SpeedMenu
					rate={rate}
					onChange={(next) => {
						setRate(next);
						setListenRate(next);
					}}
				/>
			</div>
			<div className={styles.close}>
				<IconButton
					label={t("player.close")}
					icon={<XIcon />}
					onPress={closePlayer}
				/>
			</div>
		</section>
	);
}
