// SPDX-License-Identifier: AGPL-3.0-only

import type { UseQueryResult } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import type { FocusMode } from "../../app/focusMode";
import { goBack, type ListRoute } from "../../app/router";
import { ApiError } from "../../lib/api";
import type { Item } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { useEscape } from "../../lib/shortcuts";
import { Bar } from "../../ui/Bar";
import { Button } from "../../ui/Button";
import { Notice } from "../../ui/Card";
import { AlertIcon } from "../../ui/icons/icons";
import { useIsAway } from "../offline/reach";
import { isNetworkError } from "../status/status";
import { BackButton } from "./BackButton";
import styles from "./Reader.module.css";

/** The reader until its article is there: Back, in the toolbar's place so
    that nothing moves once it loads, and why it can't be shown. */
export function ArticlePlaceholder({
	query,
	route,
	focus,
	onFocus,
}: {
	query: UseQueryResult<Item>;
	route: ListRoute;
	focus: FocusMode | null;
	/** Told that something here, which goes once the article loads, took
	    the focus. */
	onFocus: () => void;
}) {
	const back = useCallback(() => goBack({ ...route, itemId: null }), [route]);
	useEscape(focus?.isFocused ? null : back);
	// The last failure, kept while the article is asked for again.
	const [error, setError] = useState(query.error);
	if (query.error && query.error !== error) setError(query.error);
	// A lost connection shows its banner and loads the article once back: it
	// is said here only if that failed too, or if this device reads offline.
	const isAway = useIsAway();
	const isSaid =
		error && (isAway || !isNetworkError(error) || query.errorUpdateCount > 1);
	const isGone = error instanceof ApiError && error.status === 404;
	return (
		// biome-ignore lint/a11y/noStaticElementInteractions: only listens
		<div onFocus={onFocus}>
			<Bar>
				<BackButton onBack={back} />
			</Bar>
			{isSaid && (
				<div className={styles.content}>
					<Notice
						role="alert"
						icon={<AlertIcon />}
						action={
							!isGone && (
								<Button
									isPending={query.isFetching}
									onPress={() => void query.refetch()}
								>
									{t("list.retry")}
								</Button>
							)
						}
					>
						{/* What Skip to the article goes to. */}
						<h2 className={styles.failure} tabIndex={-1}>
							{error.message}
						</h2>
					</Notice>
				</div>
			)}
		</div>
	);
}
