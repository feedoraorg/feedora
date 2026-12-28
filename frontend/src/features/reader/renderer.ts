// SPDX-License-Identifier: AGPL-3.0-only

// The Markdown renderer with the interface's strings, loaded on demand
// (./reader): the strings' calls stay out of the initial bundle with it.
import { t } from "../../lib/i18n";
import { type Labels, type Options, renderMarkdown } from "./markdown";

/** The UI strings the renderer's HTML holds. */
const markdownLabels = (): Labels => ({
	copy: t("reader.copy"),
	video: (host) => t("reader.video", { host }),
	audio: (host) => t("reader.audio", { host }),
	audioFile: (host) => t("reader.media.audioFile", { host }),
	play: t("reader.media.play"),
	playOn: (card) => t("reader.playOn", { card }),
	openFile: t("player.openFile"),
	openVideo: t("reader.media.openVideo"),
	openAudio: t("reader.media.openAudio"),
	page: (site) => t("reader.hackerNews.article", { site }),
	image: t("reader.openImage"),
	description: t("topic.description"),
	showMore: t("showMore.label"),
});

/** Renders Markdown as `renderMarkdown` does, in the interface's language. */
export function render(
	markdown: string,
	articleUrl: string,
	options?: Options,
): string {
	return renderMarkdown(markdown, articleUrl, markdownLabels(), options);
}
