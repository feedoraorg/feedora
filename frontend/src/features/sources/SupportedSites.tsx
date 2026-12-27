// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../../lib/api";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { DialogActions, DialogBody } from "../../ui/Dialog";
import { Link } from "../../ui/Link";
import { SearchField } from "../../ui/SearchField";
import { useStatusData } from "../status/useStatus";
import { DOCS_URL } from "../system/about";
import { SourceIcon } from "./SourceIcon";
import styles from "./SupportedSites.module.css";
import {
	matchingSites,
	SITE_GROUPS,
	type SupportedSite,
	siteName,
} from "./supported";

/** Everything a source can be, by how it is read: what can be added from
    each site, its limit, and its documentation (product §2, Supported
    sites). The rows are the server's (`GET /api/sources/supported`). */
export function SupportedSites({ onClose }: { onClose: () => void }) {
	const [typed, setTyped] = useState("");
	const { data, error } = useQuery({
		queryKey: ["supported-sites"],
		queryFn: ({ signal }) => api("get", "/api/sources/supported", { signal }),
		// They change with the version alone.
		staleTime: Number.POSITIVE_INFINITY,
	});
	const browser = useStatusData()?.browser;
	const hasBrowser = browser !== undefined && browser !== "absent";
	const shown = data && matchingSites(data, typed);
	return (
		<div className={styles.sites}>
			<SearchField
				label={t("sources.filter")}
				placeholder={t("sources.filter")}
				value={typed}
				onChange={setTyped}
			/>
			<DialogBody>
				<p role="status" className={styles.status}>
					{error
						? error.message
						: !shown
							? t("savedSearch.loading")
							: shown.length === 0 && t("sources.none")}
				</p>
				{SITE_GROUPS.map((group) => {
					const sites = shown?.filter((site) => site.group === group) ?? [];
					return (
						sites.length > 0 && (
							<section key={group} className={styles.group}>
								<h3 className={styles.heading}>
									{t(`supportedSites.group.${group}`)}
								</h3>
								<ul className={styles.list}>
									{sites.map((site) => (
										<SiteRow
											key={site.id}
											site={site}
											hasBrowser={hasBrowser}
										/>
									))}
								</ul>
							</section>
						)
					);
				})}
			</DialogBody>
			<DialogActions>
				<Button onPress={onClose}>{t("dialog.close")}</Button>
			</DialogActions>
		</div>
	);
}

/** One site. Its link is its documentation, or the browser's setting for a
    site read through it, once there is one to sign in with. */
function SiteRow({
	site,
	hasBrowser,
}: {
	site: SupportedSite;
	hasBrowser: boolean;
}) {
	const name = siteName(site);
	return (
		<li className={styles.site}>
			<span className={styles.icon}>
				<SourceIcon kind={site.kind} src={null} />
			</span>
			<div className={styles.text}>
				<p className={styles.name}>{name}</p>
				{site.turned_off && (
					<p className={styles.off}>{t("source.turnedOff")}</p>
				)}
				<p>{t(`site.${site.id}.add`)}</p>
				<code className={styles.example} dir="ltr">
					{site.example}
				</code>
				<p className={styles.limit}>{t(`site.${site.id}.limit`)}</p>
				{site.group === "browser" && hasBrowser ? (
					<Link href="/settings#browser">{t("browser.title")}</Link>
				) : (
					<Link
						href={DOCS_URL + site.docs}
						label={`${t("supportedSites.docs")}: ${name}`}
						isExternal
					>
						{t("supportedSites.docs")}
					</Link>
				)}
			</div>
		</li>
	);
}
