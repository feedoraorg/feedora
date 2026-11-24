import { useQueryClient } from "@tanstack/react-query";
import { type FormEvent, lazy, Suspense, useRef, useState } from "react";
import { ApiError, api } from "../../lib/api";
import type {
	FeedChoice,
	SavedPage,
	Source,
	SourcePreview,
} from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { DialogActions } from "../../ui/Dialog";
import { Link } from "../../ui/Link";
import { RadioGroup } from "../../ui/RadioGroup";
import { TextField } from "../../ui/TextField";
import { DISCOVERY_KEY, useDiscovery } from "../discovery/discovery";
import { savePage } from "../pages/saved";
import { LoadFailed } from "../settings/SettingsPage";
import { STATUS_KEY } from "../status/status";
import styles from "./AddSourceForm.module.css";
import { SourceIcon } from "./SourceIcon";
import { MASK, SOURCES_KEY } from "./sources";

// Loaded when a page is analyzed: most sources have a feed.
const Discovery = lazy(() =>
	import("../discovery/Discovery").then(
		(module) => ({ default: module.Discovery }),
		() => ({ default: LoadFailed }),
	),
);

export type AddSourceFormProps = {
	/** Runs once the source is added; the form is then empty again. */
	onAdded: (source: Source) => void;
	/** Runs once the pasted page is saved as an article instead; without it,
	    pages can't be saved from the form. */
	onSaved?: (saved: SavedPage) => void;
	/** Shown before Add, as in a dialog. */
	onCancel?: () => void;
	autoFocus?: boolean;
	/** Gives this source the previewed URL instead of adding one, with Save
	    in place of Add. */
	source?: Source;
};

type Step = "previewing" | "choosing" | "adding" | "saving" | "finding" | null;

/** Paste → preview (kind, title, icon, the last headlines, or the feeds of a
    page to pick from) → Add. Nothing is stored before Add. A pasted page,
    with or without a feed, can be saved as an article instead. */
export function AddSourceForm({
	onAdded,
	onSaved,
	onCancel,
	autoFocus,
	source: editing,
}: AddSourceFormProps) {
	const queryClient = useQueryClient();
	// A URL with hidden credentials must be typed again in full.
	const [url, setUrl] = useState(
		editing && !editing.url.includes(MASK) ? editing.url : "",
	);
	// The feeds of the pasted page, when it links to several.
	const [feeds, setFeeds] = useState<FeedChoice[]>([]);
	const [chosen, setChosen] = useState<string | null>(null);
	const [source, setSource] = useState<SourcePreview | null>(null);
	// The pasted page, when it can be saved: it has no feed (`noFeed`), or it
	// is a page that links to one.
	const [page, setPage] = useState<string | null>(null);
	const [noFeed, setNoFeed] = useState(false);
	// The pasted URL's problem shows on the field, a later step's below.
	const [urlError, setUrlError] = useState<string | null>(null);
	const [error, setError] = useState<string | null>(null);
	const [pending, setPending] = useState<Step>(null);
	// Answers to a request made before the latest change are dropped.
	const latest = useRef(0);

	const run = async <T,>(
		step: Step,
		request: () => Promise<T>,
		onError: (message: string, code: string | null) => void,
	): Promise<T | undefined> => {
		const id = ++latest.current;
		setPending(step);
		setUrlError(null);
		setError(null);
		try {
			const result = await request();
			return id === latest.current ? result : undefined;
		} catch (failure) {
			if (id === latest.current) {
				if (failure instanceof ApiError) onError(failure.message, failure.code);
				else onError(t("error.unknown"), null);
			}
			return undefined;
		} finally {
			if (id === latest.current) setPending(null);
		}
	};

	// A page's analysis, under way or waiting for its review: shown in place
	// of the form, also when the dialog was closed meanwhile.
	// Not while a source's address is edited, whatever was asked before; the
	// analysis of a source's page shows in that source's details.
	const asked = useDiscovery(!editing).data;
	const discovery = editing
		? undefined
		: asked && {
				...asked,
				proposal: asked.proposal?.source_id == null ? asked.proposal : null,
			};
	// Back from an analysis, the field takes the focus its view had.
	const wasFinding = useRef(false);

	const find = async () => {
		if (!page) return;
		const proposal = await run(
			"finding",
			() => api("post", "/api/sources/discover", { body: { url: page } }),
			setError,
		);
		if (proposal)
			queryClient.setQueryData(DISCOVERY_KEY, { ...discovery, proposal });
	};

	const preview = (pasted: string) =>
		api("post", "/api/sources/preview", {
			body: { url: pasted, source_id: editing?.id },
		});

	const submit = async (event: FormEvent<HTMLFormElement>) => {
		event.preventDefault();
		const pasted = url.trim();
		if (!pasted || pending === "adding" || pending === "saving") return;
		setFeeds([]);
		setChosen(null);
		setSource(null);
		setPage(null);
		setNoFeed(false);
		const savable = onSaved !== undefined && !editing;
		const found = await run(
			"previewing",
			() => preview(pasted),
			(message, code) => {
				if (savable && code === "no_feed_found") {
					setPage(pasted);
					setNoFeed(true);
				} else setUrlError(message);
			},
		);
		if (!found) return;
		setFeeds(found.feeds);
		setSource(found.source);
		// A feed's own address is no page to save.
		if (savable && (found.feeds.length > 0 || found.source?.url !== pasted))
			setPage(pasted);
	};

	const choose = async (feed: string) => {
		setChosen(feed);
		setSource(null);
		const found = await run(
			"choosing",
			() => preview(feed),
			(message) => {
				// Picking the same feed again retries it.
				setChosen(null);
				setError(message);
			},
		);
		if (found) setSource(found.source);
	};

	const add = async () => {
		if (!source) return;
		const added = await run(
			"adding",
			async () => {
				const stored = editing
					? await api("patch", "/api/sources/{source_id}", {
							path: { source_id: editing.id },
							body: { url: source.url },
						})
					: await api("post", "/api/sources", { body: { url: source.url } });
				// Even when the dialog closed meanwhile: the source is stored.
				void queryClient.invalidateQueries({ queryKey: SOURCES_KEY });
				void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
				return stored;
			},
			setError,
		);
		if (!added) return;
		edit("");
		onAdded(added);
	};

	const save = async () => {
		if (!page) return;
		const saved = await run(
			"saving",
			() => savePage(queryClient, page),
			setError,
		);
		if (!saved) return;
		edit("");
		onSaved?.(saved);
	};

	const busy =
		pending === "adding" || pending === "saving" || pending === "finding";

	// Any change to the URL starts over.
	const edit = (value: string) => {
		latest.current++;
		setUrl(value);
		setFeeds([]);
		setChosen(null);
		setSource(null);
		setPage(null);
		setNoFeed(false);
		setUrlError(null);
		setError(null);
		setPending(null);
	};

	if (discovery?.proposal) {
		wasFinding.current = true;
		return (
			<Suspense fallback={<p>{t("savedSearch.loading")}</p>}>
				<Discovery
					proposal={discovery.proposal}
					onAdded={(added) => {
						edit("");
						onAdded(added);
					}}
					onSaved={
						onSaved &&
						((saved) => {
							edit("");
							onSaved(saved);
						})
					}
					onClose={onCancel}
				/>
			</Suspense>
		);
	}
	// A page can be analyzed where it can be saved; `sentTo` is where to.
	const sentTo = page && discovery ? discovery.sent_to : undefined;
	return (
		<form className={styles.form} onSubmit={submit}>
			<div className={styles.paste}>
				<TextField
					label={t("addSource.url")}
					description={t("addSource.urlHelp")}
					value={url}
					onChange={edit}
					inputMode="url"
					autoComplete="off"
					spellCheck="false"
					autoFocus={autoFocus || wasFinding.current}
					isDisabled={busy}
					isInvalid={urlError !== null}
					errorMessage={urlError ?? undefined}
				/>
				<Button
					type="submit"
					isPending={pending === "previewing"}
					isDisabled={busy}
				>
					{t("addSource.preview")}
				</Button>
			</div>
			{feeds.length > 0 && (
				<div className={styles.feeds}>
					<RadioGroup
						label={t("addSource.feeds")}
						options={feeds.map((feed) => ({
							id: feed.url,
							label: feed.title || feed.url,
						}))}
						value={chosen}
						onChange={choose}
						isDisabled={pending === "choosing" || busy}
					/>
					<p role="status" className={styles.meta}>
						{pending === "choosing" && t("addSource.loading")}
					</p>
				</div>
			)}
			{source && <Preview source={source} />}
			{/* The lesser way for a page with a feed: a link, not one more
			    button among the dialog's. */}
			{sentTo && !noFeed && (
				<p className={styles.instead}>
					<Button
						variant="link"
						isPending={pending === "finding"}
						isDisabled={busy || pending === "choosing"}
						onPress={find}
					>
						{t("discovery.findInstead")}
					</Button>
				</p>
			)}
			{/* Always there, so that the note is announced when it appears. */}
			<div role="status" className={styles.status}>
				{noFeed && <p className={styles.meta}>{t("addSource.noFeed")}</p>}
				{noFeed && sentTo === null && (
					<p className={styles.meta}>
						{t("discovery.setUp")}{" "}
						<Link href="/settings#models">{t("settings.models")}</Link>
					</p>
				)}
				{noFeed && sentTo && (
					<p className={styles.meta}>{t("discovery.sends", sentTo)}</p>
				)}
			</div>
			{error && (
				<p role="alert" className={styles.error}>
					{error}
				</p>
			)}
			<DialogActions>
				{onCancel && (
					<Button onPress={onCancel} isDisabled={busy}>
						{t("dialog.cancel")}
					</Button>
				)}
				{sentTo && noFeed && (
					<Button
						isPending={pending === "finding"}
						isDisabled={busy || pending === "choosing"}
						onPress={find}
					>
						{t("discovery.find")}
					</Button>
				)}
				{noFeed ? (
					<Button
						variant="primary"
						isPending={pending === "saving"}
						isDisabled={pending === "finding"}
						onPress={save}
					>
						{t("addSource.savePage")}
					</Button>
				) : (
					<>
						{page && (
							<Button
								isPending={pending === "saving"}
								isDisabled={
									pending === "adding" ||
									pending === "choosing" ||
									pending === "finding"
								}
								onPress={save}
							>
								{t("addSource.saveInstead")}
							</Button>
						)}
						<Button
							variant="primary"
							isDisabled={
								!source || pending === "saving" || pending === "finding"
							}
							isPending={pending === "adding"}
							onPress={add}
						>
							{t(editing ? "dialog.save" : "addSource.add")}
						</Button>
					</>
				)}
			</DialogActions>
		</form>
	);
}

/** What adding gives: the source's icon, name and kind, and its newest
    headlines. */
function Preview({ source }: { source: SourcePreview }) {
	return (
		<section aria-label={t("addSource.preview")} className={styles.preview}>
			<div className={styles.head}>
				<SourceIcon kind={source.kind} src={source.icon_url} />
				<div className={styles.names}>
					<p className={styles.title} dir="auto">
						{source.title}
					</p>
					<p className={styles.meta}>{t(`kind.${source.kind}`)}</p>
				</div>
			</div>
			{source.headlines.length > 0 ? (
				<ul className={styles.headlines}>
					{source.headlines.map((headline) => (
						<li key={headline.url} dir="auto">
							{headline.title}
						</li>
					))}
				</ul>
			) : (
				<p className={styles.meta}>{t("addSource.noHeadlines")}</p>
			)}
		</section>
	);
}
