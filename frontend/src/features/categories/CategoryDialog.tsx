// SPDX-License-Identifier: AGPL-3.0-only

import { Suspense, useState } from "react";
import type { Category } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { whenOpened } from "../../lib/whenOpened";
import { Dialog } from "../../ui/Dialog";
import { LoadFailed } from "../settings/SettingsPage";
import { useCategories } from "./categories";

// Loaded when first opened: most visits only read the list.
const EditCategory = whenOpened(
	() => import("./EditCategory").then((m) => m.EditCategory),
	LoadFailed,
);

/** A category view's Edit dialog, opened from its header: name, delete. */
export function CategoryDialog({
	id,
	isOpen,
	onOpenChange,
}: {
	id: number;
	isOpen: boolean;
	onOpenChange: (isOpen: boolean) => void;
}) {
	const found = useCategories().data?.find((category) => category.id === id);
	// The last one known: an open dialog keeps its name when the category
	// leaves the list, deleted here or elsewhere.
	const [category, setCategory] = useState<Category | undefined>(found);
	if (found && found !== category) setCategory(found);
	return (
		<Dialog
			title={t("category.title")}
			isOpen={isOpen && !!category}
			onOpenChange={onOpenChange}
		>
			{(close) =>
				category && (
					<Suspense fallback={<p>{t("category.loading")}</p>}>
						<EditCategory category={category} onClose={close} />
					</Suspense>
				)
			}
		</Dialog>
	);
}
