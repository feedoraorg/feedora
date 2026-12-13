import { QueryClient } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Highlight, Item } from "../../lib/apiTypes";
import { itemKey } from "../list/items";
import {
	changeNote,
	HIGHLIGHTS_KEY,
	makeHighlight,
	removeHighlight,
} from "./highlights";
import { isChangingHighlights } from "./pending";

const api = vi.hoisted(() => vi.fn());
const showToast = vi.hoisted(() => vi.fn());
vi.mock("../../lib/api", async (actual) => ({
	...(await actual<typeof import("../../lib/api")>()),
	api,
}));
vi.mock("../../ui/toasts", () => ({ showToast }));

const { ApiError } = await import("../../lib/api");

const ITEM = 7;

function stored(id: number, start: number, note: string | null = null) {
	return {
		id,
		item_id: ITEM,
		quote: `quote ${start}`,
		prefix: "",
		suffix: "",
		start,
		note,
		created_at: "2026-01-02T03:04:05Z",
	} satisfies Highlight;
}

function setup(highlights: Highlight[] = []) {
	const queryClient = new QueryClient();
	queryClient.setQueryData(itemKey(ITEM), { id: ITEM, highlights } as Item);
	const shown = () =>
		queryClient.getQueryData<Item>(itemKey(ITEM))?.highlights ?? [];
	return { queryClient, shown };
}

const anchor = (start: number) => ({
	quote: `quote ${start}`,
	prefix: "",
	suffix: "",
	start,
});

beforeEach(() => {
	api.mockReset();
	showToast.mockReset();
});

describe("makeHighlight", () => {
	it("shows a draft at once and the stored highlight once answered", async () => {
		const { queryClient, shown } = setup([stored(1, 50)]);
		let answer: (value: Highlight) => void = () => {};
		api.mockReturnValue(new Promise((resolve) => (answer = resolve)));

		const made = makeHighlight(queryClient, ITEM, anchor(10));
		expect(shown().map((h) => h.start)).toEqual([10, 50]);
		expect(shown()[0]?.id).toBeLessThan(0);
		expect(isChangingHighlights(ITEM)).toBe(true);

		answer(stored(2, 10));
		expect(await made).toEqual(stored(2, 10));
		expect(shown().map((h) => h.id)).toEqual([2, 1]);
		expect(isChangingHighlights(ITEM)).toBe(false);
	});

	it("replaces the highlights it merges and joins their notes", async () => {
		const { queryClient, shown } = setup([
			stored(1, 10, "first"),
			stored(2, 30, "second"),
		]);
		api.mockResolvedValue(stored(3, 10, "first\nsecond"));

		const made = makeHighlight(queryClient, ITEM, anchor(10), {
			merges: [1, 2],
		});
		expect(shown()).toHaveLength(1);
		expect(shown()[0]?.note).toBe("first\nsecond");
		await made;

		expect(api).toHaveBeenCalledWith(
			"post",
			"/api/items/{item_id}/highlights",
			expect.objectContaining({
				body: expect.objectContaining({ merges: [1, 2], note: null }),
			}),
		);
		expect(shown().map((h) => h.id)).toEqual([3]);
	});

	it("rolls back and says so when the server refuses", async () => {
		const { queryClient, shown } = setup([stored(1, 10, "kept")]);
		api.mockRejectedValue(new ApiError(422, "validation_error", "no"));

		expect(
			await makeHighlight(queryClient, ITEM, anchor(10), { merges: [1] }),
		).toBeNull();
		expect(shown()).toEqual([stored(1, 10, "kept")]);
		expect(showToast).toHaveBeenCalledOnce();
		expect(isChangingHighlights(ITEM)).toBe(false);
	});

	it("rolls back without a toast when offline", async () => {
		const { queryClient, shown } = setup();
		api.mockRejectedValue(new ApiError(0, "network_error", "offline"));

		await makeHighlight(queryClient, ITEM, anchor(10));
		expect(shown()).toEqual([]);
		expect(showToast).not.toHaveBeenCalled();
	});
});

describe("removeHighlight", () => {
	it("removes at once, with an Undo that makes it again", async () => {
		const { queryClient, shown } = setup([stored(1, 10, "note")]);
		api.mockResolvedValueOnce(undefined);

		await removeHighlight(queryClient, stored(1, 10, "note"));
		expect(shown()).toEqual([]);
		expect(api).toHaveBeenCalledWith(
			"delete",
			"/api/highlights/{highlight_id}",
			{
				path: { highlight_id: 1 },
			},
		);

		api.mockResolvedValueOnce(stored(4, 10, "note"));
		showToast.mock.calls[0]?.[1].onUndo();
		expect(shown().map((h) => h.start)).toEqual([10]);
		await vi.waitFor(() => expect(shown()[0]?.id).toBe(4));
		expect(api).toHaveBeenLastCalledWith(
			"post",
			"/api/items/{item_id}/highlights",
			expect.objectContaining({
				body: expect.objectContaining({ start: 10, note: "note" }),
			}),
		);
	});

	it("takes it out of the Highlights view at once", async () => {
		const { queryClient } = setup([stored(1, 10), stored(2, 30)]);
		const key = [...HIGHLIGHTS_KEY, ""];
		queryClient.setQueryData(key, {
			pages: [
				{ highlights: [stored(2, 30), stored(1, 10)], next_cursor: null },
			],
			pageParams: [null],
		});
		api.mockReturnValue(new Promise(() => {}));

		void removeHighlight(queryClient, stored(1, 10));
		expect(
			queryClient
				.getQueryData<{ pages: { highlights: Highlight[] }[] }>(key)
				?.pages[0]?.highlights.map((h) => h.id),
		).toEqual([2]);
	});

	it("ignores a highlight removed already elsewhere", async () => {
		const { queryClient, shown } = setup([stored(1, 10)]);
		api.mockRejectedValue(new ApiError(404, "not_found", "gone"));

		await removeHighlight(queryClient, stored(1, 10));
		expect(shown()).toEqual([]);
		expect(showToast).toHaveBeenCalledOnce();
	});

	it("puts it back when the removal fails, and Undo then does nothing", async () => {
		const { queryClient, shown } = setup([stored(1, 10), stored(2, 30)]);
		api.mockRejectedValue(new ApiError(500, "server_error", "oops"));

		await removeHighlight(queryClient, stored(1, 10));
		expect(shown().map((h) => h.id)).toEqual([1, 2]);
		expect(showToast).toHaveBeenCalledTimes(2);

		api.mockClear();
		showToast.mock.calls[0]?.[1].onUndo();
		expect(api).not.toHaveBeenCalled();
		expect(shown().map((h) => h.id)).toEqual([1, 2]);
	});
});

describe("changeNote", () => {
	it("shows the note at once and keeps the server's", async () => {
		const { queryClient, shown } = setup([stored(1, 10)]);
		api.mockResolvedValue(stored(1, 10, "Saved"));

		const saving = changeNote(queryClient, stored(1, 10), "Saved ");
		expect(shown()[0]?.note).toBe("Saved ");
		await saving;
		expect(api).toHaveBeenCalledWith(
			"patch",
			"/api/highlights/{highlight_id}",
			{
				path: { highlight_id: 1 },
				body: { note: "Saved " },
			},
		);
		expect(shown()[0]?.note).toBe("Saved");
	});

	it("removes a note saved empty, and sends nothing when unchanged", async () => {
		const { queryClient, shown } = setup([stored(1, 10, "old")]);
		api.mockResolvedValue(stored(1, 10));

		await changeNote(queryClient, stored(1, 10, "old"), "  ");
		expect(api).toHaveBeenCalledWith(
			"patch",
			"/api/highlights/{highlight_id}",
			expect.objectContaining({ body: { note: null } }),
		);
		expect(shown()[0]?.note).toBeNull();

		api.mockClear();
		await changeNote(queryClient, stored(1, 10), "");
		expect(api).not.toHaveBeenCalled();
	});

	it("rolls back with a toast after a failure", async () => {
		const { queryClient, shown } = setup([stored(1, 10, "old")]);
		api.mockRejectedValue(new ApiError(500, "server_error", "oops"));

		await changeNote(queryClient, stored(1, 10, "old"), "new");
		expect(shown()[0]?.note).toBe("old");
		expect(showToast).toHaveBeenCalledOnce();
	});

	it("drops a highlight removed meanwhile elsewhere", async () => {
		const { queryClient, shown } = setup([stored(1, 10)]);
		api.mockRejectedValue(new ApiError(404, "not_found", "gone"));

		await changeNote(queryClient, stored(1, 10), "new");
		expect(shown()).toEqual([]);
		expect(showToast).not.toHaveBeenCalled();
	});
});
