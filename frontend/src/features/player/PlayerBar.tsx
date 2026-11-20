import { useEffect, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import { t } from "../../lib/i18n";
import { IconButton } from "../../ui/IconButton";
import { XIcon } from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { CheckMenuItem, Menu, MenuTrigger } from "../../ui/Menu";
import { Slider } from "../../ui/Slider";
import { BackIcon, ForwardIcon, PauseBarsIcon, PlayIcon } from "./icons";
import styles from "./PlayerBar.module.css";
import { audioElement, closePlayer, type Playing } from "./player";
import {
	clearPosition,
	readRate,
	SAVE_EVERY_SECONDS,
	SKIP_SECONDS,
	SPEEDS,
	storePosition,
	storeRate,
	timeLabel,
} from "./position";

/** The bar at the bottom of the app (architecture §12) for the app's one
    audio element (./player): play/pause, a seek bar, ±15 s, speed, the
    digest's title and close, and the lock screen's controls. The position
    is kept on this device, every 15 s and on pause. Keyed by the digest, so
    that another one starts afresh. */
export type PlayerBarProps = { playing: Playing };

export function PlayerBar({ playing }: PlayerBarProps) {
	const { locale } = useLocale();
	const audio = audioElement();
	const [paused, setPaused] = useState(audio.paused);
	const [time, setTime] = useState(audio.currentTime);
	const [duration, setDuration] = useState(known(audio.duration));
	const [rate, setRate] = useState(readRate);
	const [failed, setFailed] = useState(false);
	const saved = useRef(audio.currentTime);
	const { id, title } = playing;

	// The element's events, read again on mount: it may have moved on before.
	useEffect(() => {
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
				storePosition(id, now);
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
				storePosition(id, audio.currentTime);
		};
		const onEnded = () => clearPosition(id);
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
		return () => {
			for (const [name, handler] of events)
				audio.removeEventListener(name, handler);
		};
	}, [audio, id]);

	const seek = (to: number) => {
		const length = known(audio.duration);
		if (length === 0) return;
		const at = Math.min(Math.max(to, 0), length);
		audio.currentTime = at;
		setTime(at);
	};
	const toggle = () => {
		if (audio.paused) audio.play().catch(() => {});
		else audio.pause();
	};

	// The lock screen's and the headset's controls, where the browser has them.
	const seekRef = useRef(seek);
	seekRef.current = seek;
	useEffect(() => {
		if (!("mediaSession" in navigator)) return;
		const session = navigator.mediaSession;
		session.metadata = new MediaMetadata({ title, artist: "Feedora" });
		const handlers: [MediaSessionAction, MediaSessionActionHandler][] = [
			["play", () => audio.play().catch(() => {})],
			["pause", () => audio.pause()],
			[
				"seekbackward",
				(details) =>
					seekRef.current(
						audio.currentTime - (details.seekOffset ?? SKIP_SECONDS),
					),
			],
			[
				"seekforward",
				(details) =>
					seekRef.current(
						audio.currentTime + (details.seekOffset ?? SKIP_SECONDS),
					),
			],
			["seekto", (details) => seekRef.current(details.seekTime ?? 0)],
		];
		for (const [action, handler] of handlers) {
			try {
				session.setActionHandler(action, handler);
			} catch {
				// An action this browser doesn't know.
			}
		}
		return () => {
			session.metadata = null;
			for (const [action] of handlers) {
				try {
					session.setActionHandler(action, null);
				} catch {}
			}
		};
	}, [audio, title]);

	const speed = (value: number) =>
		`${new Intl.NumberFormat(locale, { maximumFractionDigits: 2 }).format(value)}×`;
	const shown = Math.min(time, duration);
	// In the order they show on a wide screen: the title, the controls, close.
	return (
		<section className={styles.bar} aria-label={t("player.label")}>
			<div className={styles.top}>
				<Link href={`/digests/${id}`} className={styles.title}>
					{title}
				</Link>
				{failed && (
					<span className={styles.failed} role="alert">
						{t("player.failed")}
					</span>
				)}
			</div>
			<div className={styles.controls}>
				<IconButton
					label={t(paused ? "player.play" : "player.pause")}
					icon={paused ? <PlayIcon /> : <PauseBarsIcon />}
					onPress={toggle}
				/>
				<IconButton
					label={t("player.back")}
					icon={<BackIcon />}
					isDisabled={duration === 0}
					onPress={() => seek(audio.currentTime - SKIP_SECONDS)}
				/>
				<span className={styles.time} aria-hidden>
					{timeLabel(shown)}
				</span>
				<Slider
					label={t("player.seek")}
					value={shown}
					max={duration}
					isDisabled={duration === 0}
					valueText={t("player.position", {
						time: timeLabel(shown),
						total: timeLabel(duration),
					})}
					onChange={seek}
				/>
				<span className={styles.time} aria-hidden>
					{timeLabel(duration)}
				</span>
				<IconButton
					label={t("player.forward")}
					icon={<ForwardIcon />}
					isDisabled={duration === 0}
					onPress={() => seek(audio.currentTime + SKIP_SECONDS)}
				/>
				<MenuTrigger>
					<IconButton
						label={t("player.speed", { speed: speed(rate) })}
						icon={<span className={styles.speed}>{speed(rate)}</span>}
					/>
					<Menu
						items={SPEEDS.map((value) => ({ id: value, label: speed(value) }))}
						selectionMode="single"
						disallowEmptySelection
						selectedKeys={[rate]}
						onAction={(value) => {
							const next = Number(value);
							setRate(next);
							storeRate(next);
							audio.defaultPlaybackRate = next;
							audio.playbackRate = next;
						}}
					>
						{(item) => (
							<CheckMenuItem id={item.id} textValue={item.label}>
								{item.label}
							</CheckMenuItem>
						)}
					</Menu>
				</MenuTrigger>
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

/** A length, 0 while unknown. */
function known(seconds: number): number {
	return Number.isFinite(seconds) ? seconds : 0;
}
