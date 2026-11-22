import { lazy, Suspense, useState } from "react";
import type { Topic, TopicSuggestion } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogTrigger } from "../../ui/Dialog";
import { PlusIcon, SparklesIcon } from "../../ui/icons/icons";
import { NavButton } from "../../ui/NavLink";
import { LoadFailed } from "../settings/SettingsPage";
import { useTopics } from "./topics";

// Loaded when first opened: most visits only read the lists.
const TopicEditor = lazy(() =>
	import("./TopicEditor").then(
		(module) => ({ default: module.TopicEditor }),
		() => ({ default: LoadFailed }),
	),
);

const SuggestionsDialog = lazy(() =>
	import("./SuggestionsDialog").then(
		(module) => ({ default: module.SuggestionsDialog }),
		() => ({ default: LoadFailed }),
	),
);

function Editor({
	topic,
	suggestion,
	close,
}: {
	topic?: Topic;
	suggestion?: TopicSuggestion;
	close: () => void;
}) {
	return (
		<Suspense fallback={<p>{t("savedSearch.loading")}</p>}>
			<TopicEditor topic={topic} suggestion={suggestion} onClose={close} />
		</Suspense>
	);
}

/** "+ New topic" in the sidebar; the new topic's view opens once saved. */
export function NewTopicButton() {
	return (
		<DialogTrigger>
			<Button variant="quiet">
				<PlusIcon />
				{t("topic.new")}
			</Button>
			<Dialog title={t("topic.new")} isWide>
				{(close) => <Editor close={close} />}
			</Dialog>
		</DialogTrigger>
	);
}

/** The topic view's Edit dialog, opened from its header. */
export function EditTopicDialog({
	id,
	isOpen,
	onOpenChange,
}: {
	id: number;
	isOpen: boolean;
	onOpenChange: (isOpen: boolean) => void;
}) {
	const found = useTopics().data?.find((topic) => topic.id === id);
	// The last one known: an open dialog keeps its fields when the topic
	// leaves the list, deleted here or elsewhere.
	const [topic, setTopic] = useState<Topic | undefined>(found);
	if (found && found !== topic) setTopic(found);
	return (
		<Dialog
			title={t("topic.edit")}
			isWide
			isOpen={isOpen && !!topic}
			onOpenChange={onOpenChange}
		>
			{(close) => topic && <Editor topic={topic} close={close} />}
		</Dialog>
	);
}

/** The topic editor filled with a suggestion: Save creates the topic, Cancel
    leaves the suggestion pending. */
export function ReviewSuggestionDialog({
	suggestion,
	onClose,
}: {
	suggestion: TopicSuggestion;
	onClose: () => void;
}) {
	return (
		<Dialog
			title={t("suggestion.review")}
			isWide
			isOpen
			onOpenChange={(isOpen) => isOpen || onClose()}
		>
			{(close) => <Editor suggestion={suggestion} close={close} />}
		</Dialog>
	);
}

/** "Suggest topics" in the sidebar, with the count of pending suggestions:
    shown once a text model is set up (`count` not null). */
export function SuggestTopicsButton({ count }: { count: number }) {
	return (
		<DialogTrigger>
			<NavButton icon={<SparklesIcon />} count={count}>
				{t("suggestions.title")}
			</NavButton>
			<Dialog title={t("suggestions.title")} isWide>
				{(close) => (
					<Suspense fallback={<p>{t("savedSearch.loading")}</p>}>
						<SuggestionsDialog onClose={close} />
					</Suspense>
				)}
			</Dialog>
		</DialogTrigger>
	);
}
