// SPDX-License-Identifier: AGPL-3.0-only

import { useQueryClient } from "@tanstack/react-query";
import {
	type ReactNode,
	type RefObject,
	useCallback,
	useEffect,
	useLayoutEffect,
	useRef,
	useState,
} from "react";
import { useLocale } from "react-aria-components";
import type { Item, Highlight as Stored } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { useMediaQuery } from "../../lib/media";
import { useShortcut } from "../../lib/shortcuts";
import { Bar as AppBar } from "../../ui/Bar";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions, DialogQuestion } from "../../ui/Dialog";
import { Toolbar } from "../../ui/Toolbar";
import { follow } from "../listen/follow";
import { copyText } from "../reader/clipboard";
import { anchorOf, findAnchor, MAX_QUOTE } from "./anchor";
import {
	type BodyText,
	pointAt,
	rangeOf,
	readBody,
	selectedOffsets,
} from "./dom";
import { focusRow, HighlightList } from "./HighlightList";
import styles from "./Highlights.module.css";
import { makeHighlight, noteSaver, removeHighlight } from "./highlights";
import { canHighlight, onGoToHighlight, onHighlightList } from "./listing";
import { NoteDialog, type Unsaved } from "./NoteDialog";

// How long the selection bar stays after a press on it ends: the selection
// that the press clears may change a moment after the finger or button lifts.
const PRESS_GRACE = 300;

// The names `::highlight()` styles (Highlights.module.css is global for them).
const PAINTED = "feedora-highlight";
const NOTED = "feedora-noted";
// A touch screen's bar takes the bottom bar's place (product §5, Highlights).
const TOUCH = "(pointer: coarse)";
const GAP = 8;

type Placed = {
	highlight: Stored;
	range: Range;
	start: number;
	end: number;
};

// The highlight whose note is being written: one just made from the
// selection is saved first, so the note waits for its id.
type Noting = {
	quote: string;
	/** Where it shows, for the popover; none on a touch screen. */
	anchor: DOMRect | null;
	note: string | null;
	unsaved?: Unsaved;
	save: (note: string) => Promise<string | null>;
};

type Bar =
	| { kind: "selection"; start: number; end: number }
	| { kind: "highlight"; id: number };

export type HighlightLayerProps = {
	/** The article as stored, not its translation. */
	item: Item;
	/** The body as last rendered; a new value each time it renders. */
	rendered: { element: HTMLElement } | null;
	/** A translation shows in place of the text, which is not anchored to. */
	isTranslated: boolean;
	pane: RefObject<HTMLElement | null>;
	announce: (text: string) => void;
	/** Shows the original in place of the translation. */
	onShowOriginal?: () => void;
};

/** The article's highlights, painted over its text, and the bar that makes,
    copies and removes them (product §5, Highlights). */
export function HighlightLayer({
	item,
	rendered,
	isTranslated,
	pane,
	announce,
	onShowOriginal,
}: HighlightLayerProps) {
	const queryClient = useQueryClient();
	const isTouch = useMediaQuery(TOUCH);
	const { locale } = useLocale();
	const body = useRef<BodyText | null>(null);
	const placed = useRef(new Map<number, Placed>());
	const [bar, setBar] = useState<Bar | null>(null);
	const [noting, setNoting] = useState<Noting | null>(null);
	// The highlight whose Remove waits for an answer: it has a note.
	const [removing, setRemoving] = useState<Stored | null>(null);
	const [isListing, setListing] = useState(false);
	// The highlights found in the original text, as last anchored; none
	// known while only a translation has shown.
	const [found, setFound] = useState<ReadonlySet<number> | null>(null);
	// The highlight to scroll to once the original shows again.
	const goingTo = useRef<number | null>(null);
	useEffect(
		() =>
			onHighlightList((itemId) => {
				if (itemId !== item.id) return;
				// Its Escape is the list's now.
				setBar(null);
				setListing(true);
			}),
		[item.id],
	);
	// A row of the Highlights view: its highlight, now or once anchored.
	useEffect(
		() =>
			onGoToHighlight((itemId, id) => {
				if (itemId !== item.id) return false;
				const found = placed.current.get(id);
				if (found) scrollTo(found.range);
				else goingTo.current = id;
				return true;
			}),
		[item.id],
	);
	// While a finger presses the bar: its tap may clear the selection before
	// the press ends, which must not take the bar away under it.
	const pressing = useRef(false);
	const element = rendered?.element ?? null;
	// The render anchored to: none while a translation shows.
	const anchoredRender = !isTranslated && canHighlight() ? rendered : null;
	const anchored = anchoredRender?.element ?? null;

	// Read the text and find every highlight in it again, after each render
	// and each change of the highlights.
	useLayoutEffect(() => {
		placed.current = new Map();
		body.current = anchoredRender ? readBody(anchoredRender.element) : null;
		const text = body.current;
		if (!text) return;
		for (const highlight of item.highlights) {
			const found = findAnchor(text.index, highlight);
			if (!found) continue;
			const [start, end] = found;
			placed.current.set(highlight.id, {
				highlight,
				range: rangeOf(text, start, end),
				start,
				end,
			});
		}
		const all = [...placed.current.values()];
		CSS.highlights.set(
			PAINTED,
			new Highlight(...all.map((each) => each.range)),
		);
		CSS.highlights.set(
			NOTED,
			new Highlight(
				...all.filter((each) => each.highlight.note).map((each) => each.range),
			),
		);
		setFound(new Set(placed.current.keys()));
		const target = goingTo.current;
		goingTo.current = null;
		const found = target === null ? undefined : placed.current.get(target);
		if (found) scrollTo(found.range);
		return () => {
			CSS.highlights.delete(PAINTED);
			CSS.highlights.delete(NOTED);
		};
	}, [anchoredRender, item.highlights]);

	// The selection bar follows the selection inside the body.
	useEffect(() => {
		if (!element) return;
		let frame = 0;
		const onChange = () => {
			cancelAnimationFrame(frame);
			frame = requestAnimationFrame(() => {
				// A translation is not anchored to: only whether text of it is
				// selected matters.
				const offsets = isTranslated
					? translatedSelection(element)
					: body.current && selectedOffsets(element, body.current);
				setBar((shown) => {
					if (offsets) return { kind: "selection", ...offsetsOf(offsets) };
					return shown?.kind === "selection" && !pressing.current
						? null
						: shown;
				});
			});
		};
		document.addEventListener("selectionchange", onChange);
		// Text selected before this module loaded.
		onChange();
		return () => {
			cancelAnimationFrame(frame);
			document.removeEventListener("selectionchange", onChange);
		};
	}, [element, isTranslated]);

	// A tap or click on a highlight opens its bar.
	useEffect(() => {
		if (!anchored) return;
		const onClick = (event: MouseEvent) => {
			const target = event.target instanceof Element ? event.target : null;
			if (target?.closest("a, button, video, audio, iframe")) return;
			if (!getSelection()?.isCollapsed) return;
			const hit = highlightAt(placed.current, event.clientX, event.clientY);
			if (!hit) {
				setBar((shown) => (shown?.kind === "highlight" ? null : shown));
				return;
			}
			// Its bar, not Listen's jump to the paragraph (features/listen).
			event.stopPropagation();
			setBar({ kind: "highlight", id: hit.highlight.id });
		};
		anchored.addEventListener("click", onClick);
		return () => {
			anchored.removeEventListener("click", onClick);
		};
	}, [anchored]);

	// A highlight's bar goes with its highlight, and Escape closes it.
	const shownHighlight =
		bar?.kind === "highlight"
			? item.highlights.find(
					(highlight) => highlight.id === bar.id && highlight.id > 0,
				)
			: undefined;
	useEffect(() => {
		if (bar?.kind === "highlight" && !shownHighlight) setBar(null);
	}, [bar, shownHighlight]);
	// Escape closes the bar before anything else hears it (Back, dialogs);
	// a press outside the bar and the text closes a highlight's.
	const box = useRef<HTMLDivElement>(null);
	useEffect(() => {
		if (!bar) return;
		const onKeyDown = (event: KeyboardEvent) => {
			if (event.key !== "Escape" || event.defaultPrevented) return;
			event.preventDefault();
			event.stopImmediatePropagation();
			if (bar.kind === "selection") getSelection()?.removeAllRanges();
			setBar(null);
		};
		const onPointerDown = (event: PointerEvent) => {
			const target = event.target instanceof Node ? event.target : null;
			if (bar.kind !== "highlight" || !target) return;
			if (box.current?.contains(target) || element?.contains(target)) return;
			setBar(null);
		};
		document.addEventListener("keydown", onKeyDown, true);
		document.addEventListener("pointerdown", onPointerDown, true);
		return () => {
			document.removeEventListener("keydown", onKeyDown, true);
			document.removeEventListener("pointerdown", onPointerDown, true);
		};
	}, [bar, element]);

	// Highlights the selection; with `withNote`, then opens its note.
	const highlight = useCallback(
		(withNote = false) => {
			if (bar?.kind !== "selection" || !anchored) return false;
			// Read again: the text may have changed since it was rendered.
			const text = readBody(anchored);
			const live = selectedOffsets(anchored, text);
			if (!live && text.index.text !== body.current?.index.text) return false;
			let [start, end] = live ?? [bar.start, bar.end];
			// The highlights it touches become one with it; one still on its way
			// to the server is left as it is.
			const merges: number[] = [];
			for (const each of placed.current.values()) {
				if (each.highlight.id < 0) continue;
				if (each.end < start || each.start > end) continue;
				merges.push(each.highlight.id);
				start = Math.min(start, each.start);
				end = Math.max(end, each.end);
			}
			const anchor = anchorOf(text.index, start, end);
			if (!anchor) return false;
			getSelection()?.removeAllRanges();
			setBar(null);
			const made = makeHighlight(queryClient, item.id, anchor, { merges });
			void made.then((stored) => stored && announce(t("highlights.done")));
			if (withNote) {
				const notes = item.highlights
					.filter((each) => merges.includes(each.id) && each.note)
					.map((each) => each.note);
				setNoting({
					quote: anchor.quote,
					anchor: isTouch
						? null
						: rangeOf(text, start, end).getBoundingClientRect(),
					note: notes.join("\n") || null,
					save: noteSaver(queryClient, item.id, anchor, made, merges),
				});
			}
		},
		[bar, anchored, item.id, item.highlights, queryClient, announce, isTouch],
	);
	const canMake =
		bar?.kind === "selection" &&
		!isTranslated &&
		body.current !== null &&
		anchorOf(body.current.index, bar.start, bar.end) !== null;
	const isTooLong =
		bar?.kind === "selection" &&
		!isTranslated &&
		!canMake &&
		bar.end - bar.start > MAX_QUOTE;
	useShortcut("highlight", canMake ? () => highlight() : null);

	// What opened the note or the question may be gone once it closes, such as
	// a highlight's bar or its row's menu: the focus then goes back to the
	// list, else to the article's title.
	const listing = useRef<HTMLDivElement>(null);
	const isAsking = noting !== null || removing !== null;
	useEffect(() => {
		if (!isAsking) return;
		return () => {
			requestAnimationFrame(() => {
				if (listing.current) return focusRow(listing.current);
				if (document.activeElement !== document.body) return;
				pane.current
					?.querySelector<HTMLElement>("h2[tabindex='-1']")
					?.focus({ preventScroll: true });
			});
		};
	}, [isAsking, pane]);
	const editNote = (highlight: Stored, anchor: DOMRect | null) =>
		setNoting({
			quote: highlight.quote,
			anchor,
			note: highlight.note,
			save: noteSaver(queryClient, item.id, highlight, highlight),
		});
	// A note was written by hand, and Undo lasts 6 s: asked first.
	const remove = (highlight: Stored) => {
		if (highlight.note) setRemoving(highlight);
		else void removeHighlight(queryClient, highlight);
	};
	const isMounted = useRef(true);
	const nowNoting = useRef(noting);
	useEffect(() => {
		isMounted.current = true;
		return () => {
			isMounted.current = false;
		};
	}, []);
	useEffect(() => {
		nowNoting.current = noting;
	}, [noting]);
	const note = noting && (
		<NoteDialog
			quote={noting.quote}
			note={noting.note}
			unsaved={noting.unsaved}
			anchor={noting.anchor}
			onOpenChange={(isOpen) => {
				if (!isOpen) setNoting(null);
			}}
			onSave={noting.save}
			onUnsaved={(unsaved) => {
				if (!isMounted.current || nowNoting.current) return false;
				// A dialog: the text may have scrolled from under the popover.
				setNoting({ ...noting, anchor: null, unsaved });
				return true;
			}}
		/>
	);
	const question = removing && (
		<Dialog
			title={t("highlights.removeTitle")}
			role="alertdialog"
			isOpen
			onOpenChange={(isOpen) => {
				if (!isOpen) setRemoving(null);
			}}
		>
			{(close) => (
				<>
					<DialogQuestion>{t("highlights.removeText")}</DialogQuestion>
					<blockquote className={styles.quote}>{removing.note}</blockquote>
					<DialogActions>
						<Button onPress={close}>{t("dialog.cancel")}</Button>
						<Button
							variant="danger"
							onPress={() => {
								close();
								void removeHighlight(queryClient, removing);
							}}
						>
							{t("highlights.remove")}
						</Button>
					</DialogActions>
				</>
			)}
		</Dialog>
	);
	const listed = item.highlights.filter((each) => each.id > 0);
	const isEmptied = isListing && item.highlights.length === 0;
	useEffect(() => {
		if (isEmptied) setListing(false);
	}, [isEmptied]);
	const list = isListing && (
		<HighlightList
			ref={listing}
			highlights={listed}
			isFound={(each) => found?.has(each.id) ?? true}
			onOpenChange={setListing}
			onGoTo={(each) => {
				const found = placed.current.get(each.id);
				if (found) return scrollTo(found.range);
				if (!onShowOriginal) return;
				goingTo.current = each.id;
				onShowOriginal();
			}}
			// Over the list, which stays: no place in the text to point at.
			onNote={(each) => editNote(each, null)}
			onCopy={(each) => void copyText(each.quote, t("reader.copied"))}
			onRemove={remove}
		/>
	);
	const dialogs = (
		<>
			{list}
			{note}
			{question}
		</>
	);
	if (!bar || !element) return dialogs;
	const copy = (text: string) => {
		void copyText(text, t("reader.copied"));
		setBar(null);
	};
	const button = (label: string, onPress: () => void) => (
		<Button key={label} variant="quiet" onPress={onPress}>
			{label}
		</Button>
	);
	const actions: ReactNode[] = [];
	if (bar.kind === "selection") {
		if (isTranslated && onShowOriginal)
			actions.push(
				button(t("reader.showOriginal"), () => {
					setBar(null);
					onShowOriginal();
				}),
			);
		if (canMake)
			actions.push(
				button(t("highlights.highlight"), () => highlight()),
				button(t("highlights.note"), () => highlight(true)),
			);
		if (isTooLong)
			actions.push(
				<p key="tooLong" className={styles.tooLong}>
					{t("highlights.tooLong", {
						max: new Intl.NumberFormat(locale).format(MAX_QUOTE),
					})}
				</p>,
			);
		// A touch screen's own selection menu copies.
		if (!isTouch)
			actions.push(
				button(t("reader.copy"), () => copy(getSelection()?.toString() ?? "")),
			);
	} else if (shownHighlight) {
		actions.push(
			button(t("highlights.note"), () => {
				setBar(null);
				const place = placed.current.get(shownHighlight.id)?.range;
				editNote(
					shownHighlight,
					isTouch ? null : (place?.getBoundingClientRect() ?? null),
				);
			}),
			button(t("reader.copy"), () => copy(shownHighlight.quote)),
			button(t("highlights.remove"), () => {
				setBar(null);
				remove(shownHighlight);
			}),
		);
	}
	if (actions.length === 0) return dialogs;
	return (
		<>
			{dialogs}
			<FloatingBar
				box={box}
				isTouch={isTouch}
				pressing={pressing}
				pane={pane}
				rangeOf={() =>
					bar.kind === "selection"
						? getSelection()?.rangeCount
							? getSelection()?.getRangeAt(0)
							: null
						: (placed.current.get(bar.id)?.range ?? null)
				}
				label={
					bar.kind === "selection"
						? t("highlights.selectionBar")
						: t("highlights.highlightBar")
				}
			>
				{actions}
			</FloatingBar>
		</>
	);
}

/** Scrolls the highlight's paragraph under the top bar, unless it shows. */
function scrollTo(range: Range) {
	const node = range.startContainer;
	const parent = node instanceof Element ? node : node.parentElement;
	const block =
		parent?.closest("p, li, blockquote, pre, figcaption, td, h2, h3, h4") ??
		parent;
	if (block) follow(block);
}

function offsetsOf([start, end]: [number, number]) {
	return { start, end };
}

/** The highlight under `x`, `y`: the caret's point within its range and the
    point within one of its boxes, so that a click beside it is no hit. One
    still on its way to the server has no bar yet. */
function highlightAt(
	placed: Map<number, Placed>,
	x: number,
	y: number,
): Placed | undefined {
	const point = pointAt(x, y);
	if (!point) return undefined;
	return [...placed.values()].find(
		(each) =>
			each.highlight.id > 0 &&
			each.range.isPointInRange(point.node, point.offset) &&
			[...each.range.getClientRects()].some(
				(box) =>
					x >= box.left && x <= box.right && y >= box.top && y <= box.bottom,
			),
	);
}

/** Whether text of the (translated) body is selected: an empty range for
    the bar, which offers no Highlight there. */
function translatedSelection(element: HTMLElement): [number, number] | null {
	const selection = getSelection();
	if (!selection || selection.isCollapsed || selection.rangeCount === 0)
		return null;
	return selection.getRangeAt(0).intersectsNode(element) ? [0, 0] : null;
}

/** The bar: beside the end of its range on a computer (its left end in
    right-to-left text), kept in view as the pane scrolls; in the bottom
    bar's place on a touch screen. Pressing it keeps the selection. */
function FloatingBar({
	box,
	isTouch,
	pressing,
	pane,
	rangeOf: currentRange,
	label,
	children,
}: {
	box: RefObject<HTMLDivElement | null>;
	isTouch: boolean;
	pressing: RefObject<boolean>;
	pane: RefObject<HTMLElement | null>;
	rangeOf: () => Range | null | undefined;
	label: string;
	children: ReactNode;
}) {
	const place = useRef(currentRange);
	place.current = currentRange;
	useLayoutEffect(() => {
		const element = box.current;
		if (isTouch || !element) return;
		const move = () => {
			const range = place.current();
			const rects = range?.getClientRects();
			const last = rects?.[rects.length - 1];
			if (!range || !last) return;
			const container = range.endContainer;
			const holder =
				container instanceof Element ? container : container.parentElement;
			const rtl = holder ? getComputedStyle(holder).direction === "rtl" : false;
			const { width, height } = element.getBoundingClientRect();
			const below = last.bottom + GAP;
			const top =
				below + height <= innerHeight ? below : last.top - GAP - height;
			const end = rtl ? last.left : last.right;
			const left = Math.min(
				Math.max(GAP, end - width / 2),
				innerWidth - width - GAP,
			);
			element.style.translate = `${Math.round(left)}px ${Math.round(top)}px`;
		};
		move();
		const scroller = pane.current;
		scroller?.addEventListener("scroll", move, { passive: true });
		addEventListener("resize", move);
		return () => {
			scroller?.removeEventListener("scroll", move);
			removeEventListener("resize", move);
		};
	});
	const onPress = () => {
		pressing.current = true;
		const done = new AbortController();
		const release = () => {
			done.abort();
			setTimeout(() => {
				pressing.current = false;
			}, PRESS_GRACE);
		};
		addEventListener("pointerup", release, { signal: done.signal });
		addEventListener("pointercancel", release, { signal: done.signal });
	};
	return (
		// biome-ignore lint/a11y/noStaticElementInteractions: keeps the selection
		<div
			ref={box}
			className={isTouch ? styles.bottom : styles.floating}
			onMouseDown={(event) => event.preventDefault()}
			onPointerDownCapture={onPress}
		>
			{isTouch ? (
				<AppBar label={label} edge="bottom">
					{children}
				</AppBar>
			) : (
				<Toolbar label={label} className={styles.actions}>
					{children}
				</Toolbar>
			)}
		</div>
	);
}
