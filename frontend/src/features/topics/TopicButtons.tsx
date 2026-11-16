import { lazy, Suspense, useState } from "react";
import type { Topic } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogTrigger } from "../../ui/Dialog";
import { IconButton } from "../../ui/IconButton";
import { PlusIcon, SlidersIcon } from "../../ui/icons/icons";
import { LoadFailed } from "../settings/SettingsPage";
import { useTopics } from "./topics";

// Loaded when first opened: most visits only read the lists.
const TopicEditor = lazy(() =>
	import("./TopicEditor").then(
		(module) => ({ default: module.TopicEditor }),
		() => ({ default: LoadFailed }),
	),
);

function Editor({ topic, close }: { topic?: Topic; close: () => void }) {
	return (
		<Suspense fallback={<p>{t("savedSearch.loading")}</p>}>
			<TopicEditor topic={topic} onClose={close} />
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

/** The topic view's Edit button and dialog. */
export function EditTopicButton({ id }: { id: number }) {
	const found = useTopics().data?.find((topic) => topic.id === id);
	// The last one known: an open dialog keeps its fields when the topic
	// leaves the list, deleted here or elsewhere.
	const [topic, setTopic] = useState<Topic | undefined>(found);
	if (found && found !== topic) setTopic(found);
	return (
		<DialogTrigger>
			<IconButton
				label={t("topic.edit")}
				icon={<SlidersIcon />}
				isDisabled={!found}
			/>
			<Dialog title={t("topic.edit")} isWide>
				{(close) => topic && <Editor topic={topic} close={close} />}
			</Dialog>
		</DialogTrigger>
	);
}
