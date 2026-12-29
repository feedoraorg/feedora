// SPDX-License-Identifier: AGPL-3.0-only

import { useEffect, useMemo, useRef, useState } from "react";
import { openUrl } from "../../app/router";
import { t } from "../../lib/i18n";
import { copyText } from "./clipboard";
import { loadMarkdown, markdownModule } from "./reader";
import { tabToScrollers } from "./scrollers";

/** A model's Markdown, as chat answers and summaries show it: rendered
    with the reader's renderer, without images, so that what a hostile
    article steered can't load anything; as plain text until the renderer
    has loaded. Relative links resolve against `url`. A code block's Copy
    button copies it. A digest's links to its `items` open them here.
    `listen` names the text for Listen (features/listen). */
export function RenderedMarkdown({
	markdown,
	url,
	lang,
	isStreaming = false,
	items,
	className,
	listen,
}: {
	markdown: string;
	url: string;
	lang: string | undefined;
	isStreaming?: boolean;
	items?: ReadonlySet<number>;
	className?: string;
	listen?: string;
}) {
	const [module, setModule] = useState(markdownModule);
	const body = useRef<HTMLDivElement>(null);
	useEffect(() => {
		if (module) return;
		let current = true;
		loadMarkdown().then(
			(loaded) => current && setModule(loaded),
			// The text shows as plain text.
			() => {},
		);
		return () => {
			current = false;
		};
	}, [module]);
	const html = useMemo(
		() =>
			module?.render(markdown, url, {
				hasImages: false,
				items,
			}) ?? null,
		[module, markdown, url, items],
	);
	useEffect(() => {
		if (html !== null && !isStreaming && body.current)
			return tabToScrollers(body.current);
	}, [html, isStreaming]);
	useEffect(() => {
		const element = body.current;
		if (!element) return;
		const onClick = (event: MouseEvent) => {
			const target = event.target instanceof Element ? event.target : null;
			const link = target?.closest("a[data-item]");
			if (link && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
				event.preventDefault();
				openUrl(link.getAttribute("href") ?? "/");
				return;
			}
			const button = target?.closest("button[data-copy]");
			const code = button?.parentElement?.querySelector("code");
			if (code) void copyText(code.textContent ?? "", t("reader.copied"));
		};
		element.addEventListener("click", onClick);
		return () => element.removeEventListener("click", onClick);
	}, []);
	return (
		<div
			ref={body}
			className={className}
			// Not before it's rendered: Listen would read the Markdown.
			data-listen={html === null ? undefined : listen}
			lang={lang}
			dir="auto"
			aria-busy={isStreaming || undefined}
			// The renderer escapes raw HTML and keeps only safe link targets
			// (reader/markdown.ts).
			// biome-ignore lint/security/noDangerouslySetInnerHtml: see above
			dangerouslySetInnerHTML={{ __html: html ?? escapeText(markdown) }}
		/>
	);
}

function escapeText(text: string): string {
	return text.replace(
		/[&<>"]/g,
		(c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c] ?? c,
	);
}
