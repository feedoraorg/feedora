import type { ItemMedia } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Link } from "../../ui/Link";
import { PlayIcon } from "../player/icons";
import { pausePlayer, play } from "../player/player";
import { timeLabel } from "../player/position";
import styles from "./Reader.module.css";

// The names people know a format by; others show their subtype.
const FORMATS: Record<string, string> = {
	"audio/mpeg": "MP3",
	"audio/mp3": "MP3",
	"audio/mp4": "M4A",
	"audio/x-m4a": "M4A",
	"audio/aac": "AAC",
	"audio/ogg": "Ogg",
	"audio/opus": "Opus",
	"audio/wav": "WAV",
	"audio/x-wav": "WAV",
	"audio/flac": "FLAC",
};

/** `url` over https, as images are (architecture §14): the CSP allows only
    https media; null for an address that is no web address. */
export function httpsUrl(url: string): string | null {
	let parsed: URL;
	try {
		parsed = new URL(url);
	} catch {
		return null;
	}
	if (parsed.protocol !== "https:" && parsed.protocol !== "http:") return null;
	parsed.protocol = "https:";
	return parsed.href;
}

/** "MP3 · cdn.example.com", with the length first when known. */
export function audioDetails(media: ItemMedia, url: string): string {
	const format =
		FORMATS[media.type] ?? media.type.split("/")[1]?.toUpperCase() ?? "";
	const host = new URL(url).hostname.replace(/^www\./, "");
	return [media.seconds ? timeLabel(media.seconds) : null, format, host]
		.filter(Boolean)
		.join(" · ");
}

/** An article's audio or video file (architecture §14), above its text:
    audio as a card whose Play plays it in the player bar, video in place
    with the browser's own controls. Nothing loads before Play. */
export function MediaFile({
	media,
	title,
	itemId,
}: {
	media: ItemMedia;
	title: string;
	itemId: number;
}) {
	const url = httpsUrl(media.url);
	if (!url) return null;
	// The link opens the file as published: an http-only host is still
	// reached, where the reader could play it only over https.
	const openFile = (
		<Link href={media.url} isExternal className={styles.link}>
			{t("player.openFile")}
		</Link>
	);
	if (media.type.startsWith("video/"))
		return (
			<figure className={styles.mediaVideo}>
				{/* biome-ignore lint/a11y/useMediaCaption: the article's own file, with no captions to give. */}
				<video
					src={url}
					controls
					playsInline
					preload="none"
					onPlay={pausePlayer}
				/>
				<figcaption>{openFile}</figcaption>
			</figure>
		);
	return (
		<section className={styles.mediaAudio} aria-label={t("reader.media.audio")}>
			<Button
				variant="primary"
				onPress={() =>
					play({
						kind: "episode",
						url,
						published: media.url,
						title,
						href: `/item/${itemId}`,
					})
				}
			>
				<PlayIcon />
				{t("reader.media.play")}
			</Button>
			<span className={styles.mediaDetails}>{audioDetails(media, url)}</span>
			{openFile}
		</section>
	);
}
