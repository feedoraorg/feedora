// SPDX-License-Identifier: AGPL-3.0-only

// What the visitor changes in the demo (architecture §4, Demo): read or
// unread, starred, picked, liked and highlights, kept in memory until the
// page reloads, and laid over the recorded answers.
import type {
	Highlight,
	Item,
	ItemRow,
	ItemState,
	NewHighlight,
	StateChange,
} from "../lib/apiTypes";

type Mark = Pick<ItemState, "read" | "starred" | "picked" | "feedback">;

// New highlights take ids past any the server gave.
const FIRST_ID = 1_000_000_000;

export class Marks {
	private states = new Map<number, Partial<Mark>>();
	/** When each article was starred or picked here, for those views' order. */
	readonly markedAt = new Map<string, number>();
	private added = new Map<number, Highlight>();
	private removed = new Set<number>();
	private notes = new Map<number, string | null>();
	private nextId = FIRST_ID;
	private clock = 0;

	/** `row` (a list row or an article) with the visitor's marks. */
	apply<T extends Pick<ItemRow, "id" | "read" | "starred" | "picked">>(
		row: T,
	): T {
		const state = this.states.get(row.id);
		return state ? { ...row, ...state } : row;
	}

	change(item: Item | ItemRow, change: StateChange): ItemState {
		const state = { ...this.states.get(item.id) };
		if (typeof change.read === "boolean") state.read = change.read;
		for (const mark of ["starred", "picked"] as const) {
			const value = change[mark];
			if (typeof value !== "boolean") continue;
			state[mark] = value;
			this.markedAt.set(`${mark}:${item.id}`, ++this.clock);
		}
		if (change.feedback !== undefined) state.feedback = change.feedback;
		this.states.set(item.id, state);
		const { read, starred, picked } = this.apply(item);
		const feedback =
			state.feedback !== undefined
				? state.feedback
				: "feedback" in item
					? item.feedback
					: null;
		return { read, starred, picked, feedback };
	}

	setRead(ids: number[], read: boolean) {
		for (const id of ids) {
			this.states.set(id, { ...this.states.get(id), read });
		}
	}

	/** `item` with the visitor's marks and highlights. */
	item(item: Item): Item {
		const highlights = [
			...item.highlights.filter(({ id }) => !this.removed.has(id)),
			...[...this.added.values()].filter((h) => h.item_id === item.id),
		]
			.map((h) =>
				this.notes.has(h.id) ? { ...h, note: this.notes.get(h.id) ?? null } : h,
			)
			.sort((a, b) => a.start - b.start);
		const state = this.states.get(item.id);
		return { ...item, ...state, highlights };
	}

	highlight(itemId: number, body: NewHighlight): Highlight {
		const highlight: Highlight = {
			id: this.nextId++,
			item_id: itemId,
			quote: body.quote,
			prefix: body.prefix ?? "",
			suffix: body.suffix ?? "",
			start: body.start,
			note: body.note ?? null,
			created_at: new Date().toISOString().replace(/\.\d+Z$/, "Z"),
		};
		// Highlights it overlapped are merged into it.
		for (const id of body.merges ?? []) this.removeHighlight(id);
		this.added.set(highlight.id, highlight);
		return highlight;
	}

	note(highlight: Highlight, note: string | null): Highlight {
		this.notes.set(highlight.id, note);
		const added = this.added.get(highlight.id);
		if (added) this.added.set(highlight.id, { ...added, note });
		return { ...highlight, note };
	}

	removeHighlight(id: number) {
		this.added.delete(id);
		this.removed.add(id);
	}

	isRemoved(id: number): boolean {
		return this.removed.has(id);
	}

	addedHighlight(id: number): Highlight | undefined {
		return this.added.get(id);
	}
}
