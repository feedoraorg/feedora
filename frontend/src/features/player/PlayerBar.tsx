// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode } from "react";
import { useEffect, useRef, useState } from "react";
import { t } from "../../lib/i18n";
import { IconButton } from "../../ui/IconButton";
import { XIcon } from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { Slider } from "../../ui/Slider";
import { useListenControls } from "../listen/controls";
import { NextIcon, PauseBarsIcon, PlayIcon, PreviousIcon } from "./icons";
import { useMediaSession } from "./mediaSession";
import styles from "./PlayerBar.module.css";
import {
	audioElement,
	closePlayer,
	episodeAt,
	type FilePlaying,
	kept,
	type Playing,
	playEpisode,
	resume,
	useRefused,
} from "./player";
import {
	clearPosition,
	SAVE_EVERY_SECONDS,
	SKIP_SECONDS,
	storePosition,
	storeRate,
	timeLabel,
	useRate,
} from "./position";
import { Speed } from "./Speed";
import { BackIcon, ForwardIcon } from "./skipIcons";

export type PlayerBarProps = { playing: Playing };

/** The bar at the bottom of the app (architecture §12), for an audio
    digest, an episode or Listen; keyed by what plays, so that the next starts
    afresh. */
export function PlayerBar({ playing }: PlayerBarProps) {
	if (playing.kind === "listen")
		return <ListenBar key={playing.key} playing={playing} />;
	const key =
		playing.kind === "digest"
			? `digest ${playing.id} ${playing.part}`
			: playing.url;
	return <FileBar key={key} playing={playing} />;
}

function FileBar({ playing }: { playing: FilePlaying }) {
	return <Bar {...useFileControls(playing)} />;
}

function ListenBar({ playing }: { playing: ListenPlaying }) {
	return <Bar {...useListenControls(playing)} />;
}

type ListenPlaying = Extract<Playing, { kind: "listen" }>;

/** A step back or forward: by 15 s, or by a paragraph. */
type Step = {
	label: string;
	icon: ReactNode;
	onPress: () => void;
	isDisabled?: boolean;
};

/** What the bar shows and does, from what plays. */
export type Controls = {
	title: string;
	href: string;
	paused: boolean;
	onToggle: () => void;
	back: Step;
	forward: Step;
	/** Play all's previous and next episodes, around back and forward. */
	episodes?: { previous: Step; next: Step };
	/** Where it is, as a slider: the time. An unknown length disables it. */
	position:
		| {
				value: number;
				max: number;
				/** The labels before and after the slider. */
				start: string;
				end: string;
				/** What a screen reader says, such as "3:12 of 11:30". */
				valueText: string;
				onChange: (value: number) => void;
		  }
		/** Or as a count, which moves by its own steps: Listen's paragraph,
		    "Paragraph 3 of 12" over a thin line. */
		| { label: string; value: number; max: number };
	/** Shown beside the title when it can't play. */
	problem?: string | null;
	/** The file itself, offered beside the problem. */
	file?: string;
};

/** The one bar (architecture §12): the title and a problem, then play or
    pause, back, the position, forward and speed, then close; in the same
    places whatever plays. */
export function Bar({
	title,
	href,
	paused,
	onToggle,
	back,
	forward,
	episodes,
	position,
	problem,
	file,
}: Controls) {
	const rate = useRate();
	// In the order they show on a wide screen: the title, the controls, close.
	return (
		<section className={styles.bar} aria-label={t("player.label")}>
			<div className={styles.top}>
				<Link href={href} className={styles.title}>
					{title}
				</Link>
				{problem && (
					<span className={styles.failed} role="alert">
						{problem}
					</span>
				)}
				{problem && file && (
					<Link href={file} isExternal className={styles.file}>
						{t("player.openFile")}
					</Link>
				)}
			</div>
			<div className={styles.controls}>
				<IconButton
					label={t(paused ? "player.play" : "player.pause")}
					icon={paused ? <PlayIcon /> : <PauseBarsIcon />}
					onPress={onToggle}
				/>
				{episodes && <IconButton {...episodes.previous} />}
				<IconButton {...back} />
				{"label" in position ? (
					<span className={styles.count}>
						{position.label}
						<span
							className={styles.line}
							aria-hidden
							style={
								{
									"--fill": `${position.max > 0 ? (position.value / position.max) * 100 : 0}%`,
								} as object
							}
						/>
					</span>
				) : (
					<>
						<span className={styles.time} aria-hidden>
							{position.start}
						</span>
						<Slider
							label={t("player.seek")}
							value={position.value}
							max={position.max}
							isDisabled={position.max === 0}
							valueText={position.valueText}
							onChange={position.onChange}
						/>
						<span className={styles.time} aria-hidden>
							{position.end}
						</span>
					</>
				)}
				<IconButton {...forward} />
				{episodes && <IconButton {...episodes.next} />}
				<Speed rate={rate} onChange={storeRate} />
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

/** An audio digest or an episode, in the app's one audio element
    (./player): ±15 s and the time, and the lock screen's play, pause and
    seeking. The position is kept on this device, every 15 s and on pause. */
function useFileControls(playing: FilePlaying): Controls {
	const audio = audioElement();
	const [paused, setPaused] = useState(audio.paused);
	const [time, setTime] = useState(audio.currentTime);
	const [duration, setDuration] = useState(known(audio.duration));
	const [failed, setFailed] = useState(false);
	const refused = useRefused();
	const saved = useRef(audio.currentTime);
	const { title } = playing;

	// The element's events, read again on mount: it may have moved on before.
	useEffect(() => {
		const where = kept(playing);
		const sync = () => {
			setPaused(audio.paused);
			setTime(audio.currentTime);
			setDuration(known(audio.duration));
		};
		const onTime = () => {
			sync();
			const now = audio.currentTime;
			if (Math.abs(now - saved.current) >= SAVE_EVERY_SECONDS) {
				saved.current = now;
				storePosition(where, now);
			}
			const length = known(audio.duration);
			if ("mediaSession" in navigator && length > 0)
				try {
					navigator.mediaSession.setPositionState({
						duration: length,
						position: Math.min(now, length),
						playbackRate: audio.playbackRate,
					});
				} catch {}
		};
		const onPause = () => {
			sync();
			if (!audio.ended && audio.currentTime > 0)
				storePosition(where, audio.currentTime);
		};
		const onEnded = () => clearPosition(where);
		const onPlay = () => {
			setFailed(false);
			sync();
		};
		const onError = () => {
			// Closing empties the source, which reports an error too.
			if (!audio.getAttribute("src")) return;
			sync();
			setFailed(true);
		};
		const events: [string, () => void][] = [
			["timeupdate", onTime],
			["durationchange", sync],
			["loadedmetadata", sync],
			["seeked", sync],
			["play", onPlay],
			["pause", onPause],
			["ended", onEnded],
			["error", onError],
		];
		for (const [name, handler] of events) audio.addEventListener(name, handler);
		sync();
		// A file that failed before the bar listened, as a missing one can.
		if (audio.error && audio.getAttribute("src")) setFailed(true);
		return () => {
			for (const [name, handler] of events)
				audio.removeEventListener(name, handler);
		};
	}, [audio, playing]);

	const seek = (to: number) => {
		const length = known(audio.duration);
		if (length === 0) return;
		const at = Math.min(Math.max(to, 0), length);
		audio.currentTime = at;
		setTime(at);
	};
	const toggle = () => {
		if (audio.paused) resume();
		else audio.pause();
	};

	const previous = episodeAt(-1);
	const next = episodeAt(1);
	const queued = playing.kind === "digest" && (playing.queue?.length ?? 0) > 1;
	useMediaSession(title, {
		play: resume,
		pause: () => audio.pause(),
		seekbackward: (details) =>
			seek(audio.currentTime - (details.seekOffset ?? SKIP_SECONDS)),
		seekforward: (details) =>
			seek(audio.currentTime + (details.seekOffset ?? SKIP_SECONDS)),
		seekto: (details) => seek(details.seekTime ?? 0),
		...(previous && { previoustrack: () => playEpisode(-1) }),
		...(next && { nexttrack: () => playEpisode(1) }),
	});

	const shown = Math.min(time, duration);
	return {
		title,
		href: playing.kind === "digest" ? `/digests/${playing.id}` : playing.href,
		paused,
		onToggle: toggle,
		back: {
			label: t("player.back"),
			icon: <BackIcon />,
			onPress: () => seek(audio.currentTime - SKIP_SECONDS),
			isDisabled: duration === 0,
		},
		forward: {
			label: t("player.forward"),
			icon: <ForwardIcon />,
			onPress: () => seek(audio.currentTime + SKIP_SECONDS),
			isDisabled: duration === 0,
		},
		episodes: queued
			? {
					previous: {
						label: t("player.previousEpisode"),
						icon: <PreviousIcon />,
						onPress: () => playEpisode(-1),
						isDisabled: !previous,
					},
					next: {
						label: t("player.nextEpisode"),
						icon: <NextIcon />,
						onPress: () => playEpisode(1),
						isDisabled: !next,
					},
				}
			: undefined,
		position: {
			value: shown,
			max: duration,
			start: timeLabel(shown),
			end: timeLabel(duration),
			valueText: t("player.position", {
				time: timeLabel(shown),
				total: timeLabel(duration),
			}),
			onChange: seek,
		},
		problem: failed || refused ? t("player.failed") : null,
		file: playing.kind === "episode" ? playing.published : undefined,
	};
}

/** A length, 0 while unknown. */
function known(seconds: number): number {
	return Number.isFinite(seconds) ? seconds : 0;
}
