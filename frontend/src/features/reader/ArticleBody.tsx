// SPDX-License-Identifier: AGPL-3.0-only

import {
	memo,
	useEffect,
	useLayoutEffect,
	useMemo,
	useRef,
	useState,
} from "react";
import { useBackClosable } from "../../app/router";
import type { ItemMedia } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { LinkButton } from "../../ui/Button";
import { Notice } from "../../ui/Card";
import { ImageViewer } from "../../ui/ImageViewer";
import { AlertIcon } from "../../ui/icons/icons";
import { pausePlayer, play } from "../player/player";
import { copyText } from "./clipboard";
import styles from "./Reader.module.css";
import { isWebUrl, loadMarkdown, markdownModule } from "./reader";
import { tabToScrollers } from "./scrollers";

// How long a Copy button shows "Copied", in milliseconds.
const COPIED_FOR = 2000;
// The pending reset of each Copy button that shows "Copied".
const timers = new WeakMap<Element, ReturnType<typeof setTimeout>>();

export type Dir = "rtl" | "ltr" | "auto";

/** The platform's player a card's Play asks for (architecture §14), on the
    address the renderer rebuilt, sandboxed; it takes the Play's place, above
    the card. */
function platformFrame(play: HTMLElement): HTMLIFrameElement {
	const frame = document.createElement("iframe");
	frame.src = play.dataset.player ?? "";
	frame.title = play.dataset.title ?? "";
	frame.setAttribute(
		"sandbox",
		"allow-scripts allow-same-origin allow-presentation allow-popups",
	);
	frame.allow = "autoplay; fullscreen; picture-in-picture; encrypted-media";
	frame.allowFullscreen = true;
	// YouTube refuses to play without the app's origin as referrer.
	frame.referrerPolicy = "strict-origin";
	frame.dataset.kind = play.dataset.kind === "audio" ? "audio" : "video";
	return frame;
}

type ArticleBodyProps = {
	markdown: string;
	url: string;
	/** The article's, for an audio file its text plays in the bar. */
	itemId: number;
	title: string;
	/** The app's host name, which some platforms' players need. */
	players: string;
	/** The article's own file, whose card shows above the text. */
	media?: ItemMedia | null;
	lang?: string;
	dir: Dir;
	/** Names the text for Listen (features/listen). */
	listen?: string;
	/** The id of the title Listen reads first. */
	listenTitle?: string;
	/** Told each time the text is rendered (features/highlights). */
	onRender?: (element: HTMLElement) => void;
};

/** The article's text, rendered once: the HTML string is inserted as is, not
    turned into React elements. Its Copy buttons and images share one
    listener; an image opens full size, and one that fails to load leaves its
    alt text. */
export const ArticleBody = memo(function ArticleBody({
	markdown,
	url,
	itemId,
	title,
	players,
	media,
	lang,
	dir,
	listen,
	listenTitle,
	onRender,
}: ArticleBodyProps) {
	const [module, setModule] = useState(markdownModule);
	const [failed, setFailed] = useState(false);
	const body = useRef<HTMLDivElement>(null);
	const [image, setImage] = useState<{ src: string; alt: string } | null>(null);
	const { isOpen: imageOpen, onOpenChange: setImageOpen } = useBackClosable();

	useEffect(() => {
		if (module) return;
		let current = true;
		loadMarkdown().then(
			(loaded) => current && setModule(loaded),
			// Opening the article again retries.
			() => current && setFailed(true),
		);
		return () => {
			current = false;
		};
	}, [module]);

	const ownAudio = media?.type.startsWith("video/") ? undefined : media?.url;
	// The heavy part, once per text.
	const html = useMemo(
		() => module?.render(markdown, url, { players, ownAudio }) ?? null,
		[module, markdown, url, players, ownAudio],
	);

	useLayoutEffect(() => {
		if (html !== null && body.current) onRender?.(body.current);
	}, [html, onRender]);

	useEffect(() => {
		if (html !== null && body.current) return tabToScrollers(body.current);
	}, [html]);

	// Before the browser runs anything else, so that no image fails unseen.
	useLayoutEffect(() => {
		const element = body.current;
		if (!element) return;
		const onClick = (event: MouseEvent) => {
			const target = event.target instanceof Element ? event.target : null;
			const opener = target?.closest<HTMLElement>("button[data-image]");
			const img = opener?.querySelector("img");
			if (opener && img) {
				// Safari and Firefox don't focus a clicked button, and the
				// viewer returns focus to the image when it closes.
				opener.focus({ preventScroll: true });
				setImage({ src: img.currentSrc || img.src, alt: img.alt });
				setImageOpen(true);
				return;
			}
			const player = target?.closest<HTMLElement>("button[data-player]");
			if (player?.dataset.player) {
				const frame = platformFrame(player);
				// The player opens at the top of its card, the row under it.
				const card = player.closest("[data-media-card]");
				if (card) card.prepend(frame);
				else player.before(frame);
				player.remove();
				// The button pressed is gone: the focus goes to the player.
				frame.focus();
				return;
			}
			const audio = target?.closest<HTMLElement>("button[data-play]");
			if (audio?.dataset.play && audio.dataset.file) {
				play({
					kind: "episode",
					url: audio.dataset.play,
					published: audio.dataset.file,
					title,
					href: `/item/${itemId}`,
				});
				return;
			}
			// Show more of a description or a transcript: the rest, the focus on
			// its first link when it starts with one, as the button goes.
			const more = target?.closest("button[data-text-more]");
			if (more) {
				const rest = more.previousElementSibling;
				if (rest instanceof HTMLElement) {
					rest.hidden = false;
					const link = rest.querySelector<HTMLElement>(
						"p:first-child>a:first-child",
					);
					if (link) link.focus();
					else {
						rest.tabIndex = -1;
						rest.focus();
					}
				}
				more.remove();
				return;
			}
			const button = target?.closest("button[data-copy]");
			const code = button?.parentElement?.querySelector("code");
			if (!button || !code) return;
			copyText(code.textContent ?? "").then((copied) => {
				if (!copied) return;
				button.textContent = t("reader.copied");
				clearTimeout(timers.get(button));
				timers.set(
					button,
					setTimeout(() => {
						button.textContent = t("reader.copy");
					}, COPIED_FOR),
				);
			});
		};
		// Load errors don't bubble.
		const onError = (event: Event) => {
			const img = event.target;
			if (!(img instanceof HTMLImageElement)) return;
			// An image without alt text that is a link's only content stays,
			// so that the link keeps something to click.
			if (!img.alt.trim() && img.closest("a")) return;
			// Its alt text is no part of the article's text, which highlights
			// are anchored to.
			const alt = document.createElement("span");
			alt.dataset.alt = "";
			alt.textContent = img.alt;
			(img.closest("button[data-image]") ?? img).replaceWith(alt);
		};
		element.addEventListener("click", onClick);
		element.addEventListener("error", onError, true);
		// A video of the text starting pauses the bar; play doesn't bubble.
		element.addEventListener("play", pausePlayer, true);
		return () => {
			element.removeEventListener("click", onClick);
			element.removeEventListener("error", onError, true);
			element.removeEventListener("play", pausePlayer, true);
		};
	}, [setImageOpen, itemId, title]);

	if (failed) {
		return (
			<div className={styles.body}>
				<Notice
					role="alert"
					icon={<AlertIcon />}
					action={
						isWebUrl(url) && (
							<LinkButton href={url} isExternal>
								{t("reader.openOriginal")}
							</LinkButton>
						)
					}
				>
					{t("reader.textFailed")}
				</Notice>
			</div>
		);
	}
	return (
		<>
			<div
				ref={body}
				className={styles.body}
				// Not before it's rendered: Listen would find nothing to read.
				data-listen={html === null ? undefined : listen}
				data-listen-title={listenTitle}
				lang={lang}
				dir={dir}
				// The renderer escapes raw HTML and keeps only safe link and image
				// targets (markdown.ts).
				// biome-ignore lint/security/noDangerouslySetInnerHtml: see above
				dangerouslySetInnerHTML={html === null ? undefined : { __html: html }}
			/>
			<ImageViewer
				image={image}
				isOpen={imageOpen}
				onOpenChange={setImageOpen}
			/>
		</>
	);
});
