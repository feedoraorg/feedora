// SPDX-License-Identifier: AGPL-3.0-only

// The changes made on this device, kept in its database until Feedora answers
// for them (architecture §14, Offline reading): none is lost with the page,
// the connection or an answer. Loaded on demand, once offline reading is on.

import { onRequestError, queryClient } from "../../app/queryClient";
import { ApiError, api } from "../../lib/api";
import type { ItemState, OfflineChange, StateChange } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { showToast } from "../../ui/toasts";
import { showAnswer } from "../list/state";
import { isFeedoraAway, whenAway } from "./reach";
import { read, write } from "./store";

// The most the server takes at once.
const BATCH = 200;
// Held while changes are sent and while the library's list is read: a list
// read before a change would undo it.
const LOCK = "feedora-changes";

/** A change as kept. Once answered it stays until the library's next list,
    which holds it. */
export type KeptChange = Omit<OfflineChange, "seconds_ago"> & {
	/** Its place in the order they were made, given by the database. */
	key?: number;
	/** When it was made, in milliseconds. */
	at: number;
	/** The article's state after it; null for an article that is gone. */
	answer?: ItemState | null;
};

/** Every change kept, in order. */
export const keptChanges = async () =>
	(await read<KeptChange[]>("changes", (store) => store.getAll())) ?? [];

const isWaiting = ({ answer }: KeptChange) => answer === undefined;

/** How many changes Feedora hasn't answered for. */
export const waitingChanges = async () =>
	(await keptChanges()).filter(isWaiting).length;

/** The keys of those it has answered for, which its next list holds. */
export const answeredChanges = async () =>
	(await keptChanges())
		.filter((change) => !isWaiting(change))
		.flatMap(({ key }) => key ?? []);

type Made = {
	state?: StateChange;
	reading_seconds?: number;
};

/** Keeps changes of the articles on this device; resolves to their ids once
    they would survive the page. */
export async function keepChanges(
	articles: { id: number; first_seen_at: string }[],
	made: Made,
): Promise<string[]> {
	const changes = articles.map(
		({ id, first_seen_at }): KeptChange => ({
			id: crypto.randomUUID(),
			item_id: id,
			first_seen_at,
			at: Date.now(),
			...made,
		}),
	);
	await write(["changes"], (store) => {
		for (const change of changes) store("changes").add(change);
	});
	return changes.map(({ id }) => id);
}

/** Sends what waits, a kept change included; resolves to the article's state
    after it, or to null while it waits for Feedora. */
export async function sendChange(id: string): Promise<ItemState | null> {
	await sendChanges();
	const change = (await keptChanges()).find((change) => change.id === id);
	return change?.answer ?? null;
}

/** Sends what waits to be sent, if Feedora answers: else it waits for the next
    time. */
export async function sendChanges(): Promise<void> {
	if (isFeedoraAway()) return;
	try {
		await Promise.race([withChangesSent(async () => {}), whenAway()]);
	} catch (error) {
		onRequestError(error);
	}
}

/** Runs `work` once every change is sent, before any other is. */
export const withChangesSent = <T>(work: () => Promise<T>) =>
	navigator.locks.request(LOCK, async () => {
		await sendAll();
		return work();
	}) as Promise<T>;

// Feedora read them and won't take them, now or later.
const isRefusal = (error: unknown) =>
	error instanceof ApiError && [400, 413, 422].includes(error.status);

async function sendAll() {
	let size = BATCH;
	while (true) {
		const changes = (await keptChanges()).filter(isWaiting).slice(0, size);
		if (changes.length === 0) return;
		let answers: (ItemState | null)[];
		try {
			({ states: answers } = await api("post", "/api/offline/changes", {
				isQuick: true,
				body: { changes: changes.map(toSend) },
			}));
		} catch (error) {
			if (!isRefusal(error)) throw error;
			// Without the refused one, found by halves, the others go.
			size = Math.ceil(changes.length / 2);
			if (changes.length > 1) continue;
			answers = [null];
		}
		size = BATCH;
		await write(["changes"], (store) => {
			for (const [n, change] of changes.entries())
				store("changes").put({ ...change, answer: answers[n] ?? null });
		});
		show(changes, answers);
	}
}

const toSend = ({
	id,
	item_id,
	first_seen_at,
	at,
	state,
	reading_seconds,
}: KeptChange): OfflineChange => ({
	id,
	item_id,
	first_seen_at,
	// The server's clock dates it: this device's may be wrong.
	seconds_ago: Math.max(0, Math.round((Date.now() - at) / 1000)),
	state,
	reading_seconds,
});

/** Shows the answers wherever the articles are loaded. */
function show(changes: KeptChange[], answers: (ItemState | null)[]) {
	for (const [n, { item_id }] of changes.entries()) {
		const answer = answers[n];
		if (answer) showAnswer(queryClient, item_id, answer);
	}
	if (changes.some(({ state }, n) => state && !answers[n]))
		showToast(t("offline.gone"));
}
