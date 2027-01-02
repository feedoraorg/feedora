// SPDX-License-Identifier: AGPL-3.0-only

// The device's database (IndexedDB), as few promises around it.

const NAME = "feedora";
const VERSION = 1;

/** - `kept`: the list and the answers read with it, by name (library.ts).
    - `articles`: each article as the reader shows it, by id.
    - `changes`: those made here, in order (changes.ts). */
export type StoreName = "kept" | "articles" | "changes";

let opening: Promise<IDBDatabase> | undefined;

function open(): Promise<IDBDatabase> {
	opening ??= new Promise<IDBDatabase>((resolve, reject) => {
		const request = indexedDB.open(NAME, VERSION);
		request.onupgradeneeded = () => {
			request.result.createObjectStore("kept");
			request.result.createObjectStore("articles");
			request.result.createObjectStore("changes", {
				keyPath: "key",
				autoIncrement: true,
			});
		};
		request.onsuccess = () => {
			const db = request.result;
			// A newer version in another tab, or the browser clearing its data.
			db.onversionchange = () => {
				db.close();
				opening = undefined;
			};
			db.onclose = () => {
				opening = undefined;
			};
			resolve(db);
		};
		request.onerror = () => reject(request.error);
	}).catch((error) => {
		opening = undefined;
		throw error;
	});
	return opening;
}

async function begin(
	stores: StoreName[],
	mode: IDBTransactionMode,
): Promise<IDBTransaction> {
	// On the disk before it says so: a change is the user's own.
	const durability = stores.includes("changes") ? "strict" : "default";
	try {
		return (await open()).transaction(stores, mode, { durability });
	} catch (error) {
		if (!(error instanceof DOMException && error.name === "InvalidStateError"))
			throw error;
		// Closed without a word, as Safari does to an app left in the background.
		opening = undefined;
		return (await open()).transaction(stores, mode, { durability });
	}
}

/** Makes `work`'s writes, all or none; resolves once they are kept. `work`
    only asks for them: a transaction ends by itself at the first wait. */
export async function write(
	stores: StoreName[],
	work: (store: (name: StoreName) => IDBObjectStore) => void,
): Promise<void> {
	const transaction = await begin(stores, "readwrite");
	return new Promise((resolve, reject) => {
		transaction.oncomplete = () => resolve();
		transaction.onabort = () => reject(transaction.error);
		work((name) => transaction.objectStore(name));
	});
}

/** Reads one answer; undefined when there is none. */
export async function read<T>(
	name: StoreName,
	ask: (store: IDBObjectStore) => IDBRequest,
): Promise<T | undefined> {
	const transaction = await begin([name], "readonly");
	const request = ask(transaction.objectStore(name));
	return new Promise((resolve, reject) => {
		request.onsuccess = () => resolve(request.result);
		request.onerror = () => reject(request.error);
	});
}

/** Whether a write failed because the browser gives no more room. */
export const isFullDisk = (error: unknown) =>
	error instanceof DOMException && error.name === "QuotaExceededError";
