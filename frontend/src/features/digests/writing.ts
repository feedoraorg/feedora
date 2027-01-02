// SPDX-License-Identifier: AGPL-3.0-only

import { useSyncExternalStore } from "react";
import { queryClient } from "../../app/queryClient";
import { navigate } from "../../app/router";
import { api } from "../../lib/api";
import type { Digest, DigestRow } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { rejoinWait } from "../../lib/rejoin";
import { createChatStream, useStream } from "../../lib/useChatStream";
import { showToast } from "../../ui/toasts";
import { ITEM_KEY, ITEMS_KEY } from "../list/items";
import { STATUS_KEY } from "../status/status";
import type { SummarySize } from "../summary/useSummarize";
import { DIGESTS_KEY, digestKey, type FormChoice } from "./digests";

/** The digest being written (product §8), followed here: the server writes
    it, so it goes on while another view is open, and its stream's end
    doesn't stop it. Stop asks the server to, and keeps nothing. */
const stream = createChatStream();

/** What the Digests page does with the writing, while it is open. */
export type WritingPage = {
	/** The text started: the dialog closes, the Writing… row shows. */
	onText: () => void;
	/** One whose connection was lost before its text started is followed
	    again: the dialog closes, if it still shows, on the Writing… row. */
	onJoin: () => void;
	/** The digest is stored. */
	onDone: (digest: Digest) => void;
};

let page: WritingPage | null = null;
// Its choice once its text started: the list's Writing… row and the reader
// pane's, also its failure there. Until then, the dialog's.
let writing: FormChoice | null = null;
let pending: FormChoice | null = null;
// The name of the digest followed, made by the page that asked for it: Stop
// and following it again reach no other, started since.
let job = "";
const listeners = new Set<() => void>();

function setWriting(choice: FormChoice | null) {
	writing = choice;
	for (const listener of listeners) listener();
}

stream.subscribe(() => {
	const run = stream.run();
	if (!pending || run?.status !== "streaming" || run.text === "") return;
	const choice = pending;
	pending = null;
	setWriting(choice);
	page?.onText();
});

/** The Digests page, while it is open: null when it goes. */
export function setWritingPage(next: WritingPage | null) {
	page = next;
}

export function writeDigest(
	choice: FormChoice,
	confirmed: boolean,
	onConfirm: (size: SummarySize) => void,
) {
	if (stream.run()?.status === "streaming") {
		// One followed from a reload or another device: the server writes
		// one at a time.
		showToast(t("error.digest_writing"));
		return;
	}
	setWriting(null);
	pending = choice;
	job = `${Date.now()}-${Math.random()}`;
	follow(choice, "/api/digests", {
		body: { ...choice, confirmed, job },
		onConfirm: (data) => {
			pending = null;
			onConfirm(data as SummarySize);
		},
	});
}

/** Follows the digest the server is writing, started before a reload or on
    another device: its text again from the first, then the rest as it
    comes. Nothing while this page follows one, or stops one. */
export function joinWriting(choice: FormChoice, name: string) {
	if (stopping || stream.run()?.status === "streaming") return;
	const isOurs = name === job && !writing;
	pending = null;
	setWriting(choice);
	if (isOurs) page?.onJoin();
	job = name;
	follow(choice, writingPath(), { method: "GET" });
}

const writingPath = () =>
	`/api/digests/writing?job=${encodeURIComponent(job)}` as const;

// Stop on its way to the server, which may still say it writes.
let stopping: Promise<unknown> | null = null;

function follow(
	choice: FormChoice,
	path: "/api/digests" | ReturnType<typeof writingPath>,
	options: {
		method?: "GET";
		body?: unknown;
		onConfirm?: (data: unknown) => void;
	},
) {
	stream.start(path, {
		...options,
		// A phone put to sleep, a connection lost: the server writes on, and
		// the stream follows it again until Feedora answers.
		rejoin: { path: writingPath(), wait: rejoinWait },
		onDone: (data) => {
			const { digest } = data as { digest: Digest };
			queryClient.setQueryData(digestKey(digest.id), digest);
			// At once, in place of the Writing… row.
			queryClient.setQueryData<DigestRow[]>(
				DIGESTS_KEY,
				(rows) => rows && [digest, ...rows.filter((r) => r.id !== digest.id)],
			);
			stored(choice);
			pending = null;
			setWriting(null);
			if (page) page.onDone(digest);
			else
				showToast(t("digests.written"), {
					action: {
						label: t("digests.open"),
						onAction: () => navigate({ view: "digests", id: digest.id }),
					},
				});
		},
		onEnd: ({ status }) => {
			pending = null;
			if (status === "stopped") {
				setWriting(null);
				// Stopped as it was stored: it shows, Picked shrinks.
				stored(choice);
				showToast(t("digests.stopped"));
				return;
			}
			if (status !== "failed") return;
			const run = stream.run();
			const code = run?.status === "failed" ? run.error.code : null;
			if (writing && code === "digest_writing") {
				// It ended while the connection was lost, and another was started:
				// stored or not, the list tells.
				setWriting(null);
				stream.clear();
				stored(choice);
			} else if (
				writing &&
				(code === "not_found" || code === "digest_stopped")
			) {
				// Gone with a restart, or stopped on another device.
				setWriting(null);
				stream.clear();
				showToast(
					t(code === "not_found" ? "digests.restarted" : "digests.stopped"),
				);
			} else if (!page) {
				// Away from Digests: the reader pane shows why, or the
				// dialog would have.
				if (writing)
					showToast(t("digests.notWritten"), {
						action: {
							label: t("digests.show"),
							onAction: () => navigate({ view: "digests", id: null }),
						},
					});
				else if (run?.status === "failed") {
					showToast(run.error.message);
					// Told: New digest opens without it.
					stream.clear();
				}
			}
		},
	});
}

/** Stops the digest being written: the server cancels its calls and
    stores nothing; the stream here ends as stopped. */
export function stopWriting() {
	if (!stream.run()) return;
	stream.stop();
	stopping = api("delete", "/api/digests/writing", { query: { job } })
		.catch(() => {
			// Ended meanwhile, or Feedora can't be reached: as it is told there.
		})
		.finally(() => {
			stopping = null;
			// Its writing_digest, which would join it again, is gone now.
			void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
		});
}

/** Refreshes what a stored digest changes. */
function stored(choice: FormChoice) {
	void queryClient.invalidateQueries({ queryKey: DIGESTS_KEY });
	// The sidebar counts it, and Picked's count drops.
	void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
	// A digest of Picked unpicks the articles it took and their stories'
	// other picks, which only the server knows.
	if (choice.view === "picked") {
		void queryClient.invalidateQueries({ queryKey: ITEMS_KEY });
		void queryClient.invalidateQueries({ queryKey: ITEM_KEY });
	}
}

/** Leaves a failed writing behind, once another digest opens. */
export function clearFailedWriting() {
	if (!writing || stream.run()?.status === "streaming") return;
	stream.clear();
	setWriting(null);
}

function subscribe(listener: () => void) {
	listeners.add(listener);
	return () => listeners.delete(listener);
}

/** The writing: its stream, and its choice once its text started. */
export function useWriting() {
	return {
		...useStream(stream),
		writing: useSyncExternalStore(subscribe, () => writing),
	};
}
