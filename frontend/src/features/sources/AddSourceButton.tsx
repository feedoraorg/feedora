import type { Source } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogTrigger } from "../../ui/Dialog";
import { PlusIcon } from "../../ui/icons/icons";
import { announceSaved } from "../pages/saved";
import { AddSourceForm } from "./AddSourceForm";

/** "+ Add source", which opens the paste, preview and add dialog, which also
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
			<Button variant="quiet">
				<PlusIcon />
				{t("addSource.open")}
			</Button>
			<Dialog title={t("addSource.title")}>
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
