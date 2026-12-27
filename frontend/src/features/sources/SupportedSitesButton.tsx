// SPDX-License-Identifier: AGPL-3.0-only

import { Suspense } from "react";
import { t } from "../../lib/i18n";
import { whenOpened } from "../../lib/whenOpened";
import { Button } from "../../ui/Button";
import { Dialog, DialogTrigger } from "../../ui/Dialog";
import { LoadFailed } from "../settings/SettingsPage";

// Loaded when first opened: few visits add a source.
const SupportedSites = whenOpened(
	() => import("./SupportedSites").then((m) => m.SupportedSites),
	LoadFailed,
);

/** The link that opens the list of everything a source can be (product §2,
    Supported sites). Any place that would name the sites shows it instead. */
export function SupportedSitesButton() {
	return (
		<DialogTrigger>
			<Button variant="link">{t("supportedSites.title")}</Button>
			<Dialog title={t("supportedSites.title")} isSteady>
				{(close) => (
					<Suspense fallback={<p>{t("savedSearch.loading")}</p>}>
						<SupportedSites onClose={close} />
					</Suspense>
				)}
			</Dialog>
		</DialogTrigger>
	);
}
