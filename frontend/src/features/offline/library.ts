// SPDX-License-Identifier: AGPL-3.0-only

// The articles this device keeps to read without Feedora (architecture §14,
// Offline reading). Loaded on demand, once offline reading is on.

import { api } from "../../lib/api";
import type { Item, OfflineList, OfflineRow, paths } from "../../lib/apiTypes";
import { answeredChanges, withChangesSent } from "./changes";
import { isOfflineOn, libraryFacts, setLibraryFacts } from "./device";
import { isFullDisk, read, write } from "./store";

// The articles asked for at once: the most the server gives.
const BATCH = 50;
// The worker (worker.ts) answers from it: the name is written there too.
const PICTURES = "feedora-pictures";
// At once, as a page does.
const PICTURES_AT_ONCE = 6;
const LOCK = "feedora-library";
const DAY = 24 * 60 * 60 * 1000;

// What the app asks for beside the lists, kept with them.
const ROUTES = [
	"/api/status",
	"/api/settings",
	"/api/sources",
	"/api/topics",
	"/api/categories",
	"/api/saved-searches",
] as const;
export type Answers = {
	[R in (typeof ROUTES)[number]]: paths[R]["get"]["response"];
};

/** The version of each article kept, by id. */
type Versions = Record<number, string>;

/** With the app's own: an upgrade may show more of an article than what an
    older one kept. */
const versionOf = ({ version }: OfflineRow) =>
	`${import.meta.env.FEEDORA_VERSION} ${version}`;

// Ends the update under way when the library is deleted.
let updating = new AbortController();

/** Reads the list again, then the articles that are new or changed. What an
    update cut short has kept stays, and the next one goes on from there. In one
    tab at a time: another's update is this one's too. */
export function updateLibrary(): Promise<void> {
	return navigator.locks.request(LOCK, { ifAvailable: true }, async (lock) => {
		if (!lock || !isOfflineOn()) return;
		updating = new AbortController();
		const { signal } = updating;
		try {
			await update(signal);
		} catch (error) {
			const facts = libraryFacts();
			if (!isFullDisk(error) || !facts) throw error;
			setLibraryFacts({ ...facts, isFull: true });
		}
	});
}

async function update(signal: AbortSignal) {
	const { list, answers, at } = await withChangesSent(() => keepList(signal));
	const icons = answers["/api/sources"].flatMap(
		({ icon_url }) => icon_url ?? [],
	);
	await keepArticles(list, signal, (articles) =>
		setLibraryFacts({ at, articles }),
	);
	await keepPictures(list.items, icons, signal);
}

/** Reads the list, which holds every change answered for. */
async function keepList(signal: AbortSignal) {
	const quick = { signal, isQuick: true, isFresh: true };
	const [list, ...read] = await Promise.all([
		api("get", "/api/offline", quick),
		...ROUTES.map(
			async (route) => [route, await api("get", route, quick)] as const,
		),
	]);
	const answers = Object.fromEntries(read) as Answers;
	const sent = await answeredChanges();
	signal.throwIfAborted();
	const at = Date.now();
	// Together, so that the sources are those of the list's rows.
	await write(["kept", "changes"], (store) => {
		store("kept").put(list, "list");
		store("kept").put(answers, "answers");
		for (const key of sent) store("changes").delete(key);
	});
	const facts = libraryFacts();
	if (facts) setLibraryFacts({ ...facts, at });
	return { list, answers, at };
}

/** `onKept` gets how many of the list's articles are kept, each time it grows. */
async function keepArticles(
	{ items }: OfflineList,
	signal: AbortSignal,
	onKept: (articles: number) => void,
) {
	const versions: Versions =
		(await read<Versions>("kept", (kept) => kept.get("versions"))) ?? {};
	const missing = items.filter((row) => versions[row.id] !== versionOf(row));
	const count = () => items.filter(({ id }) => id in versions).length;
	onKept(count());
	for (let start = 0; start < missing.length; start += BATCH) {
		const rows = missing.slice(start, start + BATCH);
		const answer = await api("get", "/api/offline/articles", {
			signal,
			isQuick: true,
			isFresh: true,
			query: { ids: rows.map(({ id }) => id).join() },
		});
		signal.throwIfAborted();
		const articles = new Map(answer.items.map((item) => [item.id, item]));
		for (const row of rows) versions[row.id] = versionOf(row);
		await write(["kept", "articles"], (store) => {
			for (const { id } of rows) keepArticle(store("articles"), id, articles);
			store("kept").put(versions, "versions");
		});
		onKept(count());
	}
	const listed = new Set(items.map(({ id }) => id));
	const old = Object.keys(versions)
		.map(Number)
		.filter((id) => !listed.has(id));
	if (old.length === 0) return;
	for (const id of old) delete versions[id];
	await write(["kept", "articles"], (store) => {
		for (const id of old) store("articles").delete(id);
		store("kept").put(versions, "versions");
	});
}

function keepArticle(
	articles: IDBObjectStore,
	id: number,
	answer: Map<number, Item>,
) {
	const item = answer.get(id);
	if (item) articles.put(item, id);
	// Deleted since the list was read: the next one is without it.
	else articles.delete(id);
}

/** Keeps the rows' pictures and the sources' icons, and no others. */
async function keepPictures(
	rows: OfflineRow[],
	icons: string[],
	signal: AbortSignal,
) {
	const cache = await caches.open(PICTURES);
	const wanted = new Set([
		...icons,
		...rows.flatMap(({ picture }) => picture ?? []),
	]);
	const kept = new Set<string>();
	for (const request of await cache.keys()) {
		const { pathname, search } = new URL(request.url);
		if (wanted.has(pathname + search)) kept.add(pathname + search);
		else await cache.delete(request);
	}
	// A picture's address changes with it; an icon's doesn't.
	const iconsAt =
		(await read<number>("kept", (store) => store.get("iconsAt"))) ?? 0;
	const refreshIcons = Date.now() - iconsAt > DAY;
	if (refreshIcons) for (const icon of icons) kept.delete(icon);
	const missing = [...wanted].filter((url) => !kept.has(url));
	for (let n = 0; n < missing.length; n += PICTURES_AT_ONCE) {
		await Promise.all(
			missing.slice(n, n + PICTURES_AT_ONCE).map(async (url) => {
				const response = await fetch(url, { signal });
				const type = response.headers.get("Content-Type");
				// Not a proxy's sign-in page in its place.
				if (response.ok && type?.startsWith("image/"))
					await cache.put(url, response);
			}),
		);
	}
	if (refreshIcons)
		await write(["kept"], (store) => store("kept").put(Date.now(), "iconsAt"));
}

/** Deletes every article kept, in all tabs; with `changes`, those not sent
    too: else they wait for the next sign-in. */
export async function deleteLibrary({ changes = false } = {}): Promise<void> {
	updating.abort();
	// After the update of another tab, which writes until its next request.
	await navigator.locks.request(LOCK, async () => {
		const sent = await answeredChanges();
		await write(["kept", "articles", "changes"], (store) => {
			store("kept").clear();
			store("articles").clear();
			if (changes) store("changes").clear();
			else for (const key of sent) store("changes").delete(key);
		});
		await caches.delete(PICTURES);
		// Last: what couldn't be deleted is tried again (toSignIn).
		setLibraryFacts(null);
	});
}
