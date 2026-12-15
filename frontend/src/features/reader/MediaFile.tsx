import type { ItemMedia } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { ExternalLinkIcon } from "../../ui/icons/icons";
import { Link } from "../../ui/Link";
import { PlayIcon } from "../player/icons";
import { pausePlayer, play } from "../player/player";
import { timeLabel } from "../player/position";
import { httpsUrl } from "./mediaUrl";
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

/** "MP3 · cdn.example.com", with the length first when known. */
export function audioDetails(media: ItemMedia, url: string): string {
	const format =
		FORMATS[media.type] ?? media.type.split("/")[1]?.toUpperCase() ?? "";
	const host = new URL(url).hostname.replace(/^www\./, "");
	return [media.seconds ? timeLabel(media.seconds) : null, format, host]
		.filter(Boolean)
		.join(" · ");
}

/** The extras row's chip for the file: Audio or Video, with its length. */
export function mediaLabel(media: ItemMedia): string {
	const kind = t(
		media.type.startsWith("video/") ? "extras.video" : "extras.audio",
	);
	return media.seconds ? `${kind} · ${timeLabel(media.seconds)}` : kind;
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
	// Open file opens the file as published: an http-only host is still
	// reached, where the reader could play it only over https.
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
				<figcaption>
					<Link href={media.url} isExternal className={styles.link}>
						{t("player.openFile")}
					</Link>
				</figcaption>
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
			<Link href={media.url} isExternal className={styles.mediaOpen}>
				<ExternalLinkIcon />
				<span>{t("player.openFile")}</span>
			</Link>
		</section>
	);
}
