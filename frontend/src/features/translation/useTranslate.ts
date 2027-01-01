// SPDX-License-Identifier: AGPL-3.0-only

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../lib/api";
import type {
	ArticleTranslation,
	DeviceTranslation,
	Item,
	OutputLanguage,
} from "../../lib/apiTypes";
import { useChatStream, useLostAnswer } from "../../lib/useChatStream";
import { itemKey } from "../list/items";
import { useStatusData } from "../status/useStatus";
import type { SummarySize } from "../summary/useSummarize";
import type { DeviceStep } from "./device";
import {
	hasDeviceTranslator,
	type Part,
	useDeviceTranslation,
	withPart,
} from "./translation";

/** What is being translated: the language asked, none for the AI output
    language, and its tag as the reader shows it. */
export type Target = { language: OutputLanguage | null; tag: string };

/** Translate (architecture §11.10): streams the article's translation into
    `target`, run by run, and puts the stored one in the article once it
    ends. Pressed again while it streams, it does nothing; leaving the
    article stops it and the server keeps nothing. A long one asks first:
    `asking` holds its size until `confirm` runs it or `cancel` drops it;
    what the device wrote is kept meanwhile and sent again.
    A failed run hides no stored translation, and choosing one ends it.
    `chosen` is the translation shown: a tag, `null` for the original, or
    undefined for the newest.

    With Prefer this browser's translator, or without a Text generation model, the
    browser's own translator goes first
    (`device`: its step) and the server checks and stores what it wrote;
    the provider translates when it can't. `run` streams meanwhile, so the
    reader shows the runs as they come, and `sources` holds each run of the
    original, once asked, so that the ones not written yet still show.
    `item` is the article as loaded. When it has no language and the browser
    finds that it is in the language asked for, nothing is sent: `own` holds
    that target until `confirm` translates it all the same or `cancel` drops
    it. */
export function useTranslate(item: Item | undefined, id: number) {
	const lang = item?.lang ?? null;
	const queryClient = useQueryClient();
	const stream = useChatStream();
	const [parts, setParts] = useState<Part[]>([]);
	const [target, setTarget] = useState<Target | null>(null);
	const [asking, setAsking] = useState<SummarySize | null>(null);
	const [own, setOwn] = useState<Target | null>(null);
	const [chosen, setChosen] = useState<string | null | undefined>();
	const [device, setDevice] = useState<DeviceStep | null>(null);
	const [sources, setSources] = useState<string[] | null>(null);
	// The server is checking what the device wrote, and has the provider
	// write the runs it couldn't, in place.
	const [isChecking, setChecking] = useState(false);
	const onDevice = useRef<AbortController | null>(null);
	// What the device wrote of the translation last sent, for `confirm`.
	const made = useRef<DeviceTranslation | null>(null);
	const [isChosen] = useDeviceTranslation();
	// The status counts topic suggestions only once a text model is set up.
	const isOnDevice = useStatusData()?.topic_suggestions === null || isChosen;
	const { start: startStream, clear, isStreaming } = stream;
	useLostAnswer(
		stream.run,
		item?.translations.find((each) => each.lang === target?.tag)?.created_at,
		() => void queryClient.invalidateQueries({ queryKey: itemKey(id) }),
		() => {
			clear();
			if (target) setChosen(target.tag);
		},
	);
	// Leaving the article ends a translation on the device too.
	useEffect(() => () => onDevice.current?.abort(), []);

	const run = useCallback(
		(next: Target, confirmed: boolean, isOwn = false) => {
			if (isStreaming || onDevice.current) return;
			setTarget(next);
			setAsking(null);
			setOwn(null);
			setParts([]);
			setSources(null);
			const runs = api("get", "/api/items/{item_id}/translation/runs", {
				path: { item_id: id },
			});
			// Without them the reader shows what is written so far, as before.
			runs.then(
				(given) => setSources(given.runs.map((each) => each.text)),
				() => {},
			);
			const send = (device: DeviceTranslation | null) => {
				made.current = device;
				setChecking(device !== null);
				startStream(`/api/items/${id}/translation`, {
					body: {
						...(next.language && { language: next.language }),
						...(confirmed && { confirmed }),
						...(device && { device }),
					},
					onConfirm: (data) => setAsking(data as SummarySize),
					onPart: (data) => setParts((shown) => withPart(shown, data as Part)),
					onDone: (data) => {
						const { translation } = data as { translation: ArticleTranslation };
						queryClient.setQueryData<Item>(
							itemKey(id),
							(item) =>
								item && {
									...item,
									translations: [
										translation,
										...item.translations.filter(
											(each) => each.lang !== translation.lang,
										),
									],
								},
						);
						setChosen(translation.lang);
					},
					onEnd: () => {
						setParts([]);
						setSources(null);
						setChecking(false);
					},
				});
			};
			if (confirmed) {
				send(made.current);
				return;
			}
			if (isOwn || !isOnDevice || !hasDeviceTranslator()) {
				send(null);
				return;
			}
			const controller = new AbortController();
			onDevice.current = controller;
			setDevice({ step: "translating" });
			// Nothing of it shows once stopped, whenever the browser lets go.
			const live =
				<T>(then: (value: T) => void) =>
				(value: T) => {
					if (!controller.signal.aborted) then(value);
				};
			import("./device")
				.then(({ translateOnDevice }) =>
					translateOnDevice({
						id,
						lang,
						target: next.tag,
						signal: controller.signal,
						onStep: live(setDevice),
						onPart: live((part) => setParts((shown) => withPart(shown, part))),
						asked: runs,
					}),
				)
				.then(
					live((device) => {
						onDevice.current = null;
						setDevice(null);
						if (device === "own") {
							setSources(null);
							setOwn(next);
							return;
						}
						// The provider translates it all: what the device wrote goes.
						if (!device) setParts([]);
						send(device);
					}),
					() => {},
				);
		},
		[id, lang, queryClient, startStream, isStreaming, isOnDevice],
	);
	const start = useCallback((next: Target) => run(next, false), [run]);
	const confirm = useCallback(() => {
		if (target) run(target, !own, !!own);
	}, [run, target, own]);
	const cancel = useCallback(() => {
		made.current = null;
		setAsking(null);
		setOwn(null);
	}, []);
	// Stop, or leaving the article: what the device wrote goes away.
	const stopDevice = useCallback(() => {
		onDevice.current?.abort();
		onDevice.current = null;
		setDevice(null);
		setParts([]);
		setSources(null);
	}, []);
	// Choosing what to show ends a failure's message.
	const choose = useCallback(
		(next: string | null | undefined) => {
			clear();
			setChosen(next);
		},
		[clear],
	);

	return {
		// The device's work shows as the stream's, the runs as they come;
		// what the provider writes after it shows once its run is done, in
		// place of the run as written.
		run:
			device || (isChecking && stream.run?.status === "streaming")
				? ({ status: "streaming", text: "" } as const)
				: stream.run,
		device,
		stopDevice,
		parts,
		sources,
		target,
		asking,
		own,
		chosen,
		choose,
		start,
		confirm,
		cancel,
	};
}
