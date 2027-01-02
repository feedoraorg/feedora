// SPDX-License-Identifier: AGPL-3.0-only

// The demo's server, in the page (architecture §4, Demo): recorded answers
// (answers.ts), with the lists, search and status computed from the recorded
// articles (lists.ts) and the visitor's marks laid over them (marks.ts).
import { fold } from "../features/search/matches";
import type {
	Highlight,
	HighlightPage,
	HighlightRow,
	Item,
	MarkRead,
	MarkUnread,
	NewHighlight,
	NoteChange,
	Settings,
	StateChange,
	Status,
	View,
} from "../lib/apiTypes";
import { type Answers, answer } from "./answers";
import {
	itemPage,
	type Lists,
	listedUpTo,
	neighbors,
	similar,
	status,
} from "./lists";
import { Marks } from "./marks";
import { search } from "./search";

/** The settings that show in the page alone, so that the demo can change them;
    the others are greyed out (features/settings/InDemo.tsx). */
const KEPT = new Set([
	"interface_language",
	"region",
	"hour_cycle",
	"article_pictures",
]);

const SETTINGS_KEY = "demo.settings";

export type DemoData = Answers & Partial<Lists>;

/** The visitor's: the times show in theirs, as if set for them. */
const deviceTimeZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;

function json(value: unknown, status = 200): Response {
	return new Response(JSON.stringify(value), {
		status,
		headers: { "Content-Type": "application/json" },
	});
}

export class DemoServer {
	readonly marks = new Marks();
	private lists: Lists;
	/** The settings changed here, of those in KEPT. */
	private settings: Partial<Settings>;

	/** `store` keeps the settings changed here when the page reloads, as a new
	    interface language makes it do. */
	constructor(
		private data: DemoData,
		private store?: Pick<Storage, "getItem" | "setItem">,
	) {
		this.settings = JSON.parse(store?.getItem(SETTINGS_KEY) ?? "{}");
		this.lists = { rows: data.rows ?? {}, lists: data.lists ?? {} };
	}

	private recorded<T>(path: string): T | undefined {
		const found = this.data.answers[`GET ${path}`];
		return found && "json" in found && found.status === 200
			? (found.json as T)
			: undefined;
	}

	private item(id: number): Item | undefined {
		return this.recorded<Item>(`/api/items/${id}`);
	}

	private highlight(id: number): Highlight | undefined {
		const added = this.marks.addedHighlight(id);
		if (added) return added;
		if (this.marks.isRemoved(id)) return undefined;
		for (const row of this.recorded<HighlightPage>("/api/highlights")
			?.highlights ?? []) {
			if (row.id === id)
				return this.item(row.item_id)?.highlights.find((h) => h.id === id);
		}
		return undefined;
	}

	/** The Highlights view: those made here first, as the newest. */
	private highlights(recorded: HighlightPage): HighlightRow[] {
		const added = this.marks.addedHighlights().map((highlight) => {
			const item =
				this.item(highlight.item_id) ?? this.lists.rows[highlight.item_id];
			return {
				...highlight,
				title: item?.title ?? "",
				source: item?.sources[0]?.title ?? null,
				lang: item?.lang,
			};
		});
		const kept = recorded.highlights
			.filter(({ id }) => !this.marks.isRemoved(id))
			.map((row) => ({ ...row, note: this.marks.noteOf(row) }));
		return [...added, ...kept];
	}

	handle(
		method: string,
		url: URL,
		body: unknown,
		signal?: AbortSignal,
	): Response {
		const verb = method.toUpperCase();
		const path = url.pathname;
		const query = url.searchParams;
		if (path === "/api/settings") {
			const recorded = this.recorded<Settings>(path);
			const change = verb === "PATCH" ? (body as Partial<Settings>) : {};
			const time_zone = deviceTimeZone();
			if (recorded && Object.keys(change).every((key) => KEPT.has(key))) {
				this.settings = { ...this.settings, ...change };
				this.store?.setItem(SETTINGS_KEY, JSON.stringify(this.settings));
				return json({ ...recorded, time_zone, ...this.settings });
			}
		}
		const itemPath = /^\/api\/items\/(\d+)(\/state|\/highlights)?$/.exec(path);
		const itemId = itemPath ? Number(itemPath[1]) : null;
		if (verb === "GET") {
			if (path === "/api/items") {
				const page = itemPage(this.lists, this.marks, query);
				if (page) return json(page);
			} else if (/^\/api\/items\/\d+\/neighbors$/.test(path)) {
				const id = Number(path.split("/")[3]);
				const found = neighbors(this.lists, this.marks, id, query);
				if (found) return json(found);
			} else if (/^\/api\/items\/\d+\/similar$/.test(path)) {
				const id = Number(path.split("/")[3]);
				const found = similar(this.lists, this.marks, id);
				if (found) return json(found);
			} else if (path === "/api/search") {
				return json(
					search(this.lists, this.marks, query, (id) => this.item(id)),
				);
			} else if (path === "/api/status") {
				// The poll asks what is new since its last answer: nothing is.
				const recorded = this.recorded<Status>("/api/status");
				if (recorded)
					return json({
						...status(this.lists, this.marks, recorded),
						time_zone: deviceTimeZone(),
					});
			} else if (itemId !== null && !itemPath?.[2]) {
				const item = this.item(itemId);
				if (item) return json(this.marks.item(item));
			} else if (path === "/api/highlights" && !query.has("cursor")) {
				const page = this.recorded<HighlightPage>(path);
				if (page) {
					const words = fold(query.get("q") ?? "").match(/\S+/g) ?? [];
					const highlights = this.highlights(page).filter((row) => {
						const text = fold(`${row.quote} ${row.note ?? ""} ${row.title}`);
						return words.every((word) => text.includes(word));
					});
					return json({ ...page, highlights });
				}
			}
			return answer(this.data, verb, url, signal);
		}
		if (verb === "PUT" && itemId !== null && itemPath?.[2] === "/state") {
			const row = this.item(itemId) ?? this.lists.rows[itemId];
			if (row) return json(this.marks.change(row, body as StateChange));
		}
		if (verb === "POST" && itemId !== null && itemPath?.[2] === "/highlights") {
			return json(this.marks.highlight(itemId, body as NewHighlight));
		}
		const highlightPath = /^\/api\/highlights\/(\d+)$/.exec(path);
		const highlight = highlightPath
			? this.highlight(Number(highlightPath[1]))
			: undefined;
		if (highlight && verb === "PATCH") {
			return json(this.marks.note(highlight, (body as NoteChange).note));
		}
		if (highlight && verb === "DELETE") {
			this.marks.removeHighlight(highlight.id);
			return new Response(null, { status: 204 });
		}
		if (verb === "POST" && path === "/api/items/mark-read") {
			const { view, id, up_to } = body as MarkRead;
			const ids = listedUpTo(
				this.lists,
				view as View,
				id ?? null,
				up_to,
			).filter((itemId) => {
				const row = this.lists.rows[itemId];
				return row !== undefined && !this.marks.apply(row).read;
			});
			this.marks.markRead(ids);
			return json({ ids, read_at: new Date().toISOString() });
		}
		if (verb === "POST" && path === "/api/items/mark-unread") {
			const { ids } = body as MarkUnread;
			return json({ ids: this.marks.markUnread(ids) });
		}
		return answer(this.data, verb, url, signal);
	}
}
