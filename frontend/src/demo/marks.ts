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
/** How an article was read here, as the server keeps it: opened, marked read,
    with another article of its story, or by Mark all as read. */
type Via = "open" | "manual" | "cluster" | "bulk";

// New highlights take ids past any the server gave.
const FIRST_ID = 1_000_000_000;

export class Marks {
	private states = new Map<number, Partial<Mark>>();
	private via = new Map<number, Via>();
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

	/** As the server's (items/state.py): an article stands for its story, so
	    reading it reads its other articles, which its mark unread gives back. */
	change(item: Item | ItemRow, change: StateChange): ItemState {
		const state = { ...this.states.get(item.id) };
		const wasRead = this.apply(item).read;
		const was = this.via.get(item.id);
		let read = change.read ?? null;
		let via = change.read_via ?? "manual";
		// 👎 on an unread article reads it.
		if (read === null && change.feedback === -1 && !wasRead) {
			read = true;
			via = "manual";
		}
		if (read !== null) state.read = read;
		for (const mark of ["starred", "picked"] as const) {
			const value = change[mark];
			if (typeof value !== "boolean") continue;
			state[mark] = value;
			this.markedAt.set(`${mark}:${item.id}`, ++this.clock);
		}
		if (change.feedback !== undefined) state.feedback = change.feedback;
		this.states.set(item.id, state);
		const story = "story" in item ? item.story : [];
		let story_changed: number[] = [];
		if (read) {
			if (via === "open" || was !== "open") this.via.set(item.id, via);
			// Opened again, its story stays as the visitor left it.
			if (was !== "open") story_changed = this.readStory(story);
		} else if (read === false) {
			this.via.delete(item.id);
			if (was !== "cluster" && was !== "bulk")
				story_changed = this.unreadStory(story);
		}
		const { starred, picked, ...shown } = this.apply(item);
		const feedback =
			state.feedback !== undefined
				? state.feedback
				: "feedback" in item
					? item.feedback
					: null;
		return { read: shown.read, starred, picked, feedback, story_changed };
	}

	private set(id: number, read: boolean) {
		this.states.set(id, { ...this.states.get(id), read });
	}

	private readStory(story: Item["story"]): number[] {
		const changed = story
			.filter(
				({ id, read }) =>
					!(this.states.get(id)?.read ?? read) || this.via.get(id) === "bulk",
			)
			.map(({ id }) => id);
		for (const id of changed) {
			this.set(id, true);
			this.via.set(id, "cluster");
		}
		return changed;
	}

	private unreadStory(story: Item["story"]): number[] {
		const readBy = (...ways: Via[]) =>
			story
				.map(({ id }) => id)
				.filter((id) => ways.includes(this.via.get(id) as Via));
		// The story was read through another of its articles too.
		if (readBy("open", "manual").length) return [];
		const changed = readBy("cluster");
		for (const id of changed) {
			this.set(id, false);
			this.via.delete(id);
		}
		return changed;
	}

	/** Mark all as read, of unread articles. */
	markRead(ids: number[]) {
		for (const id of ids) {
			this.set(id, true);
			this.via.set(id, "bulk");
		}
	}

	/** Undo of Mark all as read: those not read since in another way. */
	markUnread(ids: number[]): number[] {
		const changed = ids.filter((id) => this.via.get(id) === "bulk");
		for (const id of changed) {
			this.set(id, false);
			this.via.delete(id);
		}
		return changed;
	}

	/** `item` with the visitor's marks and highlights. */
	item(item: Item): Item {
		const highlights = [
			...item.highlights.filter(({ id }) => !this.removed.has(id)),
			...[...this.added.values()].filter((h) => h.item_id === item.id),
		]
			.map((h) => ({ ...h, note: this.noteOf(h) }))
			.sort((a, b) => a.start - b.start);
		const state = this.states.get(item.id);
		const story = item.story.map((other) => ({
			...other,
			read: this.states.get(other.id)?.read ?? other.read,
		}));
		return { ...item, ...state, story, highlights };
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

	/** A highlight's note, as last written here. */
	noteOf({ id, note }: Pick<Highlight, "id" | "note">): string | null {
		return this.notes.has(id) ? (this.notes.get(id) ?? null) : note;
	}

	removeHighlight(id: number) {
		if (!this.added.delete(id)) this.removed.add(id);
	}

	isRemoved(id: number): boolean {
		return this.removed.has(id);
	}

	addedHighlight(id: number): Highlight | undefined {
		return this.added.get(id);
	}

	/** The highlights made here, newest first. */
	addedHighlights(): Highlight[] {
		return [...this.added.values()].reverse();
	}

	/** How many highlights there are, with `recorded` in the answers. */
	countHighlights(recorded: number): number {
		return recorded - this.removed.size + this.added.size;
	}
}
