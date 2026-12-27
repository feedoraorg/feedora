// SPDX-License-Identifier: AGPL-3.0-only

import type { RefObject } from "react";
import type { FocusMode } from "../../app/focusMode";
import { t } from "../../lib/i18n";
import { PHONE, useMediaQuery } from "../../lib/media";
import { useEscape } from "../../lib/shortcuts";
import type { StreamRun } from "../../lib/useChatStream";
import { Bar } from "../../ui/Bar";
import { Button } from "../../ui/Button";
import { BackButton } from "../reader/BackButton";
import { BarMiddle, FocusButton } from "../reader/BarMiddle";
import reader from "../reader/Reader.module.css";
import { RenderedMarkdown } from "../reader/RenderedMarkdown";
import { SetupLinks } from "../summary/SummaryCard";
import { useScope } from "./choices";
import styles from "./Digests.module.css";
import { type FormChoice, scopeLabel } from "./digests";
import { streamed } from "./sections";

/** The digest being written, its text as it comes, and Stop; or why it
    failed. Its bar starts as an open digest's: Back on a phone, which shows
    the list while it is written, or Focus. */
export function WritingView({
	choice,
	run,
	pane,
	focus,
	onBack,
	onStop,
}: {
	choice: FormChoice;
	run: StreamRun;
	pane: RefObject<HTMLElement | null>;
	focus: FocusMode | null;
	onBack: () => void;
	onStop: () => void;
}) {
	const scope = useScope(choice);
	const isPhone = useMediaQuery(PHONE);
	useEscape(focus?.isFocused ? null : onBack);
	return (
		<>
			<Bar
				label={t("reader.toolbar")}
				className={isPhone ? undefined : reader.paneToolbar}
			>
				<BackButton label={t("digests.all")} onBack={onBack} />
				{focus && <FocusButton focus={focus} />}
				<BarMiddle left={null} title={scopeLabel(scope)} pane={pane} />
				{run.status === "streaming" && (
					<span className={reader.toolbarEnd}>
						<Button onPress={onStop}>{t("digests.stop")}</Button>
					</span>
				)}
			</Bar>
			<article className={reader.article} aria-label={scopeLabel(scope)}>
				<h2 className={styles.title}>{scopeLabel(scope)}</h2>
				{run.status === "failed" ? (
					<p className={styles.failed} role="alert">
						{run.error.message}
						<SetupLinks code={run.error.code} />
					</p>
				) : (
					<>
						<p className={styles.meta}>{t("digests.writingRow")}</p>
						<RenderedMarkdown
							className={styles.text}
							markdown={streamed(run.text)}
							url=""
							lang={undefined}
							isStreaming
						/>
					</>
				)}
			</article>
		</>
	);
}
