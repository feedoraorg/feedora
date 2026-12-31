// SPDX-License-Identifier: AGPL-3.0-only

import { useLocale } from "react-aria-components";
import { navigate } from "../../app/router";
import type { Source } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { formatDay } from "../../lib/time";
import { Button } from "../../ui/Button";
import { AlertIcon, BanIcon } from "../../ui/icons/icons";
import { useStatus } from "../status/useStatus";
import type { DetailsMode } from "./openDetails";
import styles from "./SourceNotice.module.css";
import { SupportedSitesButton } from "./SupportedSitesButton";
import { failingDays, signInUrl, sourceState } from "./sources";
import { useFetchNow } from "./useFetchNow";
import { useSources } from "./useSources";

export type SourceNoticeProps = {
	source: Source;
	/** Opens the source details on the address form or the confirmation.
	    None in the details themselves: their own buttons do it, and the
	    notice only says what is wrong. */
	onOpen?: (mode: DetailsMode) => void;
};

/** Above a failing source's articles, its last error and Retry now, or Edit
    URL when its mail server refuses its password; above
    a signed-out one's, Sign in on its page; above
    those of a page that changed, Analyze again and Edit URL; above a gone
    one's, Edit URL and Delete. A failing source and one of a site turned off
    link to the supported sites and their limits. Nothing for the others. */
export function SourceNotice({ source, onOpen }: SourceNoticeProps) {
	const { locale } = useLocale();
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	const state = sourceState(source, Date.now());
	// The details have their own margins.
	const look = onOpen ? `${styles.notice} ${styles.inList}` : styles.notice;
	// A retry, or the next fetch, may fix it.
	useSources({ isWatched: state !== null });
	const retry = useFetchNow(source);

	if (state === "failing" && source.login_refused) {
		return (
			<section aria-label={t("sourceNotice.label")} className={look}>
				<AlertIcon />
				<div className={styles.text}>
					<p className={styles.title}>{t("error.mail_login_refused")}</p>
				</div>
				{onOpen && (
					<Button onPress={() => onOpen("editUrl")}>
						{t("sourceDetails.editUrl")}
					</Button>
				)}
			</section>
		);
	}
	if (state === "failing") {
		const days = failingDays(source, Date.now());
		return (
			<section aria-label={t("sourceNotice.label")} className={look}>
				<AlertIcon />
				<div className={styles.text}>
					<p className={styles.title}>{plural("sourceNotice.failing", days)}</p>
					{source.last_error && (
						<p className={styles.error} dir="auto">
							{source.last_error}
						</p>
					)}
					<SupportedSitesButton />
				</div>
				{onOpen && (
					<Button onPress={() => retry.mutate()} isPending={retry.isPending}>
						{t("sourceNotice.retry")}
					</Button>
				)}
			</section>
		);
	}
	if (state === "signedOut" && source.rules?.signed_out_since) {
		return (
			<section aria-label={t("sourceNotice.label")} className={look}>
				<AlertIcon />
				<div className={styles.text}>
					<p className={styles.title}>
						{t("sourceNotice.signedOut", {
							date: formatDay(source.rules.signed_out_since, timeZone, locale),
						})}
					</p>
				</div>
				<Button
					variant="primary"
					onPress={() =>
						navigate({ view: "signIn", url: signInUrl(source.url) })
					}
				>
					{t("sourceNotice.signIn")}
				</Button>
			</section>
		);
	}
	if (state === "changed" && source.rules?.changed_since) {
		return (
			<section aria-label={t("sourceNotice.label")} className={look}>
				<AlertIcon />
				<div className={styles.text}>
					<p className={styles.title}>
						{t("sourceNotice.changed", {
							date: formatDay(source.rules.changed_since, timeZone, locale),
						})}
					</p>
				</div>
				{onOpen && (
					<div className={styles.buttons}>
						<Button onPress={() => onOpen("analyze")}>
							{t("sourceDetails.analyze")}
						</Button>
						<Button onPress={() => onOpen("editUrl")}>
							{t("sourceDetails.editUrl")}
						</Button>
					</div>
				)}
			</section>
		);
	}
	if (state === "turnedOff") {
		return (
			<section aria-label={t("sourceNotice.label")} className={look}>
				<BanIcon />
				<div className={styles.text}>
					<p className={styles.title}>{t("sourceNotice.turnedOff")}</p>
					<SupportedSitesButton />
				</div>
			</section>
		);
	}
	if (state === "gone") {
		return (
			<section aria-label={t("sourceNotice.label")} className={look}>
				<BanIcon />
				<div className={styles.text}>
					<p className={styles.title}>{t("sourceNotice.gone")}</p>
				</div>
				{onOpen && (
					<div className={styles.buttons}>
						<Button onPress={() => onOpen("editUrl")}>
							{t("sourceDetails.editUrl")}
						</Button>
						<Button variant="dangerOutline" onPress={() => onOpen("delete")}>
							{t("sourceDetails.delete")}
						</Button>
					</div>
				)}
			</section>
		);
	}
	return null;
}
