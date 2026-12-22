import type { Source } from "../../lib/apiTypes";
import { IS_DEMO } from "../../lib/demo";
import { t } from "../../lib/i18n";
import { Dialog, DialogTrigger } from "../../ui/Dialog";
import { IconButton } from "../../ui/IconButton";
import { PlusIcon } from "../../ui/icons/icons";
import { announceSaved } from "../pages/saved";
import { AddSourceForm } from "./AddSourceForm";

/** "+" beside the sidebar's Sources heading, which opens the paste, preview and add dialog, which also
    saves a page as an article. */
export function AddSourceButton({
	onAdded,
	onSaved,
}: {
	onAdded: (source: Source) => void;
	/** Runs once a page is saved, after its notice shows. */
	onSaved?: () => void;
}) {
	return (
		<DialogTrigger>
			<IconButton
				label={t("addSource.open")}
				icon={<PlusIcon />}
				isDisabled={IS_DEMO}
			/>
			<Dialog title={t("addSource.title")} isSteady>
				{(close) => (
					<AddSourceForm
						autoFocus
						onCancel={close}
						onAdded={(source) => {
							close();
							onAdded(source);
						}}
						onSaved={(saved) => {
							close();
							announceSaved(saved);
							onSaved?.();
						}}
					/>
				)}
			</Dialog>
		</DialogTrigger>
	);
}
