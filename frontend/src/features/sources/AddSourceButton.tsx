import type { Source } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogTrigger } from "../../ui/Dialog";
import { PlusIcon } from "../../ui/icons/icons";
import { AddSourceForm } from "./AddSourceForm";

/** "+ Add source", which opens the paste, preview and add dialog. */
export function AddSourceButton({
	onAdded,
}: {
	onAdded: (source: Source) => void;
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
					/>
				)}
			</Dialog>
		</DialogTrigger>
	);
}
