// SPDX-License-Identifier: AGPL-3.0-only

import {
	type ReactNode,
	useCallback,
	useEffect,
	useLayoutEffect,
	useRef,
	useState,
} from "react";
import { flushSync } from "react-dom";
import { useBackFocus } from "../../app/backFocus";
import type { FocusMode } from "../../app/focusMode";
import { type ReaderPhase, useKept } from "../../app/readerPhase";
import { goBack, navigate } from "../../app/router";
import { IS_DEMO } from "../../lib/demo";
import { t } from "../../lib/i18n";
import { ShortcutsOff } from "../../lib/shortcuts";
import { Dialog } from "../../ui/Dialog";
import { IconButton } from "../../ui/IconButton";
import { PlusIcon } from "../../ui/icons/icons";
import list from "../list/ItemList.module.css";
import reader from "../reader/Reader.module.css";
import type { PageHeader } from "../settings/SettingsPage";
import { useChoices } from "./choices";
import { DigestForm } from "./DigestForm";
import { DigestList } from "./DigestList";
import styles from "./Digests.module.css";
import {
	answerNewDigest,
	HOME,
	newDigestAsked,
	PICKED,
	storeChoice,
} from "./digests";
import { OpenDigest } from "./OpenDigest";
import { PickingView } from "./PickingView";
import { WritingView } from "./WritingView";
import {
	clearFailedWriting,
	setWritingPage,
	stopWriting,
	useWriting,
	writeDigest,
} from "./writing";

// For the app's lazy import (Shell.tsx).
export { PlayerBar } from "../player/PlayerBar";
// The Shell follows a digest the server writes from this chunk, whose
// writing module it is: one of its own added 1.8 kB to the initial JS.
export { joinWriting } from "./writing";

const REPLACE = { replace: true };

/** Digests (product §8), laid out as the Stream: the list of digests and
    the open one, `id`. New digest opens the dialog that writes one. */
export type DigestsPageProps = {
	id: number | null;
	/** Pick articles… shows (/digests/pick), New digest kept for Back. */
	isPicking?: boolean;
	header: PageHeader;
	/** Back to the top, for the list and the open digest, from the shell,
	    which keeps its controls out of this chunk's share of the libraries
	    (vite.config.ts). */
	backToTop: ReactNode;
	listClassName?: string;
	readerClassName?: string;
	/** The frame around the open digest (Shell.module.css). */
	frameClassName?: string;
	/** Closing, the reader keeps the digest it had, out of reach. */
	phase?: ReaderPhase;
	/** Whether a digest is being written into the reader pane, which a phone
	    then shows. */
	onWriting?: (isWriting: boolean) => void;
	/** Focus, while a digest is open on a wide screen (product §5). */
	focus?: FocusMode | null;
};

export function DigestsPage({
	id,
	isPicking = false,
	header,
	backToTop,
	listClassName,
	readerClassName,
	frameClassName,
	phase = "closed",
	onWriting,
	focus = null,
}: DigestsPageProps) {
	const shownId = useKept(id, phase);
	// Write digest in Picked's header opens it at once.
	const [isNew, setNew] = useState(newDigestAsked);
	useEffect(answerNewDigest, []);
	// Pick articles… from New digest opens it again on Done or Back, Picked
	// chosen; from elsewhere, Done opens it too.
	const reopen = useRef(false);
	const fromForm = useRef(false);
	const leaving = useRef(false);
	useEffect(() => {
		leaving.current = false;
		if (isPicking || !reopen.current) return;
		reopen.current = false;
		fromForm.current = false;
		setNew(true);
	}, [isPicking]);
	const pickArticles = () => {
		storeChoice(PICKED);
		reopen.current = true;
		fromForm.current = true;
		navigate({ view: "pick" });
	};
	// Cancel leaves as Done does, with From as it was.
	const donePicking = (isCancelled = false) => {
		// Once: a second Done before Back lands would go back past it.
		if (leaving.current) return;
		leaving.current = true;
		if (!isCancelled) storeChoice(PICKED);
		reopen.current = true;
		if (fromForm.current) goBack(HOME);
		else navigate(HOME, REPLACE);
	};
	const choices = useChoices();

	// The digest being written: the dialog's until its text starts, then the
	// list's Writing… row and the reader pane's (product §8). It goes on
	// while another view is open.
	const stream = useWriting();
	const writing = stream.writing;
	const shown = useRef(id);
	shown.current = id;
	const picking = useRef(isPicking);
	picking.current = isPicking;
	const toDigest = (digestId: number | null) => {
		if (digestId !== null) navigate({ view: "digests", id: digestId });
		else if (shown.current !== null) navigate(HOME);
	};
	const listPane = useRef<HTMLElement>(null);
	const readerPane = useRef<HTMLElement>(null);
	const run = stream.run;
	useEffect(() => {
		const showWriting = () => {
			setNew(false);
			toDigest(null);
		};
		setWritingPage({
			onText: showWriting,
			onJoin: () => {
				if (isNew) showWriting();
			},
			onDone: (digest) => {
				setNew(false);
				// Not away from Pick articles…, where the user went on.
				if (shown.current === null && !picking.current) toDigest(digest.id);
			},
		});
		return () => setWritingPage(null);
	});
	// Another digest opened: a failed writing is left behind.
	useEffect(() => {
		if (id !== null && !stream.isStreaming) clearFailedWriting();
	}, [id, stream.isStreaming]);
	// Back on a phone shows the list while the digest is written; its
	// Writing… row shows it again, and so does the next digest written.
	// Each piece of text makes a new run, so only a start counts.
	const [isWritingHidden, setWritingHidden] = useState(false);
	const hideWriting = useCallback(() => setWritingHidden(true), []);
	const isRunning = run !== null;
	useEffect(() => {
		if (isRunning) setWritingHidden(false);
	}, [isRunning]);
	const isWritingShown = writing !== null && !isWritingHidden;
	// Before the paint, so that a phone shows the right pane at once.
	useLayoutEffect(
		() => onWriting?.(isWritingShown),
		[isWritingShown, onWriting],
	);
	// Its pane gone, the focus goes to the list's first digest, which a
	// phone shows again at once.
	const stop = () => {
		flushSync(() => {
			stopWriting();
			onWriting?.(false);
		});
		// Not Picked articles, above the digests.
		listPane.current
			?.querySelector<HTMLElement>(`.${list.link}:not(.${styles.basket})`)
			?.focus();
	};

	useBackFocus(id, listPane, (closed) => `a[href="/digests/${closed}"]`);

	// As a list header's controls: an icon button (product §5).
	const controls = (
		<IconButton
			label={t("digests.new")}
			icon={<PlusIcon />}
			isDisabled={IS_DEMO}
			onPress={() => setNew(true)}
		/>
	);
	if (isPicking)
		return (
			<PickingView
				header={header}
				groups={choices.groups}
				onDone={() => donePicking()}
				onCancel={() => donePicking(true)}
			/>
		);
	return (
		<>
			<section
				ref={listPane}
				className={listClassName}
				aria-label={t("view.digests")}
			>
				{header(controls)}
				<DigestList
					id={id}
					writing={stream.isStreaming ? writing : null}
					onShowWriting={() => setWritingHidden(false)}
				/>
				{backToTop}
			</section>
			<section
				ref={readerPane}
				className={`${readerClassName ?? ""} ${reader.pane}`}
				aria-label={t("digests.pane")}
				data-pane="reader"
			>
				<ShortcutsOff value={phase === "closing"}>
					<div className={frameClassName} inert={phase === "closing"}>
						{shownId !== null ? (
							<OpenDigest
								key={shownId}
								id={shownId}
								pane={readerPane}
								focus={focus}
							/>
						) : writing && run ? (
							<WritingView
								choice={writing}
								run={run}
								pane={readerPane}
								focus={focus}
								onBack={hideWriting}
								onStop={stop}
							/>
						) : null}
					</div>
				</ShortcutsOff>
				{/* The pane's, which it scrolls, out of the frame. */}
				{shownId !== null && backToTop}
			</section>
			<Dialog title={t("digests.new")} isOpen={isNew} onOpenChange={setNew}>
				{(close) => (
					<DigestForm
						// Its failure, until the text starts; then the reader pane's.
						run={writing ? null : run}
						onWrite={writeDigest}
						onStop={stopWriting}
						onCancel={close}
						onPickArticles={pickArticles}
					/>
				)}
			</Dialog>
		</>
	);
}
