// SPDX-License-Identifier: AGPL-3.0-only

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { ApiError, api } from "../../lib/api";
import type { Latest, Source } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { DialogActions } from "../../ui/Dialog";
import { Link } from "../../ui/Link";
import { TextField } from "../../ui/TextField";
import { SupportedSitesButton } from "../sources/SupportedSitesButton";
import { MASK, SOURCES_KEY } from "../sources/sources";
import { Discovery } from "./Discovery";
import styles from "./Discovery.module.css";
import { DISCOVERY_KEY, useDiscovery } from "./discovery";

type Props = {
	/** A source read with rules. */
	source: Source;
	/** Asks for the page's new address first: Edit URL. */
	withAddress: boolean;
	/** Runs once the source has its new rules. */
	onDone: () => void;
	onCancel: () => void;
};

/** A new analysis of the page of a source read with rules, at its address
    or a new one: says where the page is sent, then shows what was found,
    to put in place of the source's rules. Nothing starts by itself. */
export function AnalyzeAgain({ source, withAddress, onDone, onCancel }: Props) {
	const queryClient = useQueryClient();
	const latest = useDiscovery(true).data;
	// A URL with hidden credentials must be typed again in full.
	const [url, setUrl] = useState(source.url.includes(MASK) ? "" : source.url);
	const start = useMutation({
		mutationFn: () =>
			api("post", "/api/sources/discover", {
				body: withAddress
					? { url: url.trim(), source_id: source.id }
					: { source_id: source.id },
			}),
		onSuccess: (proposal) =>
			queryClient.setQueryData<Latest>(
				DISCOVERY_KEY,
				(old) => old && { ...old, proposal },
			),
	});
	// It takes the place of the details, whose pressed button is gone.
	const form = useRef<HTMLFormElement>(null);
	useEffect(() => {
		if (!withAddress) form.current?.focus();
	}, [withAddress]);
	const proposal = latest?.proposal;
	if (proposal?.source_id === source.id) {
		return (
			<Discovery
				proposal={proposal}
				onAdded={() => {
					void queryClient.invalidateQueries({ queryKey: SOURCES_KEY });
					onDone();
				}}
				onDismissed={onCancel}
			/>
		);
	}
	const sentTo = latest?.sent_to;
	const submit = (event: FormEvent) => {
		event.preventDefault();
		start.mutate();
	};
	return (
		<form
			className={styles.discovery}
			onSubmit={submit}
			ref={form}
			tabIndex={-1}
		>
			{withAddress && (
				<TextField
					label={t("sourceDetails.address")}
					description={
						<>
							{t("discovery.newAddress")} <SupportedSitesButton />
						</>
					}
					type="url"
					inputMode="url"
					autoComplete="off"
					autoFocus
					value={url}
					onChange={setUrl}
				/>
			)}
			<p className={styles.help}>{t("discovery.again")}</p>
			{sentTo === null && (
				<p className={styles.help}>
					{t("discovery.setUp")}{" "}
					<Link href="/settings#models">{t("settings.models")}</Link>
				</p>
			)}
			{sentTo && <p className={styles.help}>{t("discovery.sends", sentTo)}</p>}
			{start.error && (
				<p role="alert" className={styles.failure}>
					{start.error instanceof ApiError
						? start.error.message
						: t("error.unknown")}
				</p>
			)}
			<DialogActions>
				<Button onPress={onCancel}>{t("dialog.cancel")}</Button>
				<Button
					type="submit"
					variant="primary"
					isDisabled={!sentTo || (withAddress && !url.trim())}
					isPending={start.isPending}
				>
					{t("sourceDetails.analyze")}
				</Button>
			</DialogActions>
		</form>
	);
}
