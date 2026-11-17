import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { api } from "../../lib/api";
import type { Item, ItemTopic } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { PlainButton } from "../../ui/Button";
import { PlusIcon, XIcon } from "../../ui/icons/icons";
import { CheckMenuItem, ControlledMenuTrigger, Menu } from "../../ui/Menu";
import { showToast } from "../../ui/toasts";
import { itemKey } from "../list/items";
import { isNetworkError, STATUS_KEY } from "../status/status";
import styles from "./ArticleTopics.module.css";
import { useTopics } from "./topics";

/** The article's topics in the reader's header, each with × to remove it,
    and "+ Topic", whose picker checks the topics it has; Edit topics in the
    ⋯ menu opens the same picker (`isPicking`). A choice shows at once, and
    goes back if it can't be saved. */
export function ArticleTopics({
	item,
	isPicking,
	onPickingChange,
}: {
	item: Item;
	isPicking: boolean;
	onPickingChange: (isPicking: boolean) => void;
}) {
	const topics = useTopics().data ?? [];
	const choose = useChooseTopic(item.id);
	const add = useRef<HTMLButtonElement>(null);
	// Focus goes to "+ Topic" when what had it is gone: Edit topics in the
	// closed ⋯ menu.
	const keepFocus = () =>
		requestAnimationFrame(() => {
			if (!document.activeElement || document.activeElement === document.body)
				add.current?.focus();
		});
	// Opened from the ⋯ menu, "+ Topic" may be out of view.
	useEffect(() => {
		if (isPicking) add.current?.scrollIntoView({ block: "nearest" });
	}, [isPicking]);
	if (topics.length === 0 && item.topics.length === 0) return null;
	const has = new Set(item.topics.map((topic) => topic.id));
	return (
		<div className={styles.topics}>
			<ul className={styles.list} aria-label={t("reader.topics")}>
				{item.topics.map((topic) => (
					<li key={topic.id} className={styles.topic}>
						<span dir="auto" title={topic.name}>
							{topic.name}
						</span>
						<PlainButton
							className={styles.remove}
							aria-label={t("reader.removeTopic", { name: topic.name })}
							onPress={() => {
								// Before the chip goes away with the focus.
								add.current?.focus();
								choose(topic, false);
							}}
						>
							<XIcon />
						</PlainButton>
					</li>
				))}
			</ul>
			{topics.length > 0 && (
				<ControlledMenuTrigger
					isOpen={isPicking}
					onOpenChange={(isOpen) => {
						onPickingChange(isOpen);
						if (!isOpen) keepFocus();
					}}
				>
					<PlainButton
						ref={add}
						className={styles.add}
						aria-label={t("reader.addTopicLabel")}
					>
						<PlusIcon />
						{t("reader.addTopic")}
					</PlainButton>
					<Menu
						placement="bottom start"
						items={topics}
						selectionMode="multiple"
						selectedKeys={has}
						onSelectionChange={(keys) => {
							if (keys === "all") return;
							for (const topic of topics) {
								if (keys.has(topic.id) !== has.has(topic.id))
									choose(
										{ id: topic.id, name: topic.name, by_user: true },
										keys.has(topic.id),
									);
							}
						}}
					>
						{(topic) => (
							<CheckMenuItem id={topic.id} textValue={topic.name}>
								<span dir="auto">{topic.name}</span>
							</CheckMenuItem>
						)}
					</Menu>
				</ControlledMenuTrigger>
			)}
		</div>
	);
}

/** Adds a topic to the article or removes it: at once in the reader, and
    back as it was if the server refuses. */
function useChooseTopic(id: number) {
	const queryClient = useQueryClient();
	const mutationKey = ["item-topics", id];
	const setTopics = (change: (topics: ItemTopic[]) => ItemTopic[]) =>
		queryClient.setQueryData<Item>(
			itemKey(id),
			(item) => item && { ...item, topics: change(item.topics) },
		);
	const toggle = (topic: ItemTopic, belongs: boolean) =>
		setTopics((topics) =>
			belongs
				? [...topics.filter((other) => other.id !== topic.id), topic].sort(
						(a, b) =>
							a.name.localeCompare(b.name, undefined, { sensitivity: "base" }),
					)
				: topics.filter((other) => other.id !== topic.id),
		);
	const { mutate } = useMutation({
		mutationKey,
		mutationFn: ({ topic, belongs }: { topic: ItemTopic; belongs: boolean }) =>
			api("put", "/api/items/{item_id}/topics", {
				path: { item_id: id },
				body: { topic_id: topic.id, belongs },
			}),
		// Sent in the order chosen.
		scope: { id: `item-topics-${id}` },
		networkMode: "always",
		onMutate: async ({ topic, belongs }) => {
			// A reload already on its way would bring back the topics before.
			await queryClient.cancelQueries({ queryKey: itemKey(id) });
			const had = queryClient
				.getQueryData<Item>(itemKey(id))
				?.topics.find((other) => other.id === topic.id);
			toggle(topic, belongs);
			return { had };
		},
		onError: (error, { topic, belongs }, context) => {
			// Undoes only this choice: later ones are still on their way.
			toggle(context?.had ?? topic, !belongs);
			if (!isNetworkError(error)) showToast(t("reader.topicFailed"));
		},
		onSuccess: (topics) => {
			// The server's answer, once no other choice is on its way.
			if (queryClient.isMutating({ mutationKey }) <= 1) setTopics(() => topics);
			// The topics' unread counts.
			void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
		},
	});
	return (topic: ItemTopic, belongs: boolean) => mutate({ topic, belongs });
}
