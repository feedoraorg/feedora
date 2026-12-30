// SPDX-License-Identifier: AGPL-3.0-only

import { useQueryClient } from "@tanstack/react-query";
import {
	type FormEvent,
	type ReactNode,
	Suspense,
	useEffect,
	useRef,
	useState,
} from "react";
import { navigate } from "../../app/router";
import { ApiError, api } from "../../lib/api";
import type {
	FeedChoice,
	SavedPage,
	Source,
	SourcePreview,
} from "../../lib/apiTypes";
import { sentences, t } from "../../lib/i18n";
import { whenOpened } from "../../lib/whenOpened";
import { Button } from "../../ui/Button";
import { DialogActions, DialogBody } from "../../ui/Dialog";
import { focusInvalid } from "../../ui/focusInvalid";
import { Link } from "../../ui/Link";
import { RadioGroup } from "../../ui/RadioGroup";
import { TextField } from "../../ui/TextField";
import { DISCOVERY_KEY, useDiscovery } from "../discovery/discovery";
import { savePage } from "../pages/saved";
import { LoadFailed } from "../settings/SettingsPage";
import { STATUS_KEY } from "../status/status";
import { useStatusData } from "../status/useStatus";
import styles from "./AddSourceForm.module.css";
import { SourceIcon } from "./SourceIcon";
import { SupportedSitesButton } from "./SupportedSitesButton";
import { MASK, SOURCES_KEY } from "./sources";

// Loaded when a page is analyzed: most sources have a feed.
const Discovery = whenOpened(
	() => import("../discovery/Discovery").then((m) => m.Discovery),
	LoadFailed,
);

/** After this long, a step under way says that some sites are slow. */
const SLOW_MS = 5_000;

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

type Step =
	| "previewing"
	| "choosing"
	| "adding"
	| "saving"
	| "finding"
	| "browsing"
	| null;

/** What Preview found at the pasted address: a feed (or feeds to pick from),
    no feed on the page, or a site that refused Feedora. */
type Found = "feed" | "noFeed" | "thread" | "refused" | null;

/** Paste, then three numbered steps (product §1): 1 Preview (kind, title,
    icon, the last headlines, or the feeds of a page to pick from) → Add;
    2 Find articles with AI; 3 Analyze with the browser, while it answers.
    The step to take next has the one primary button. Nothing is stored
    before Add. A pasted page, with or without a feed, can be saved as an
    article instead. */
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
	// The pasted address when it is a page, which steps 2 and 3 analyze and
	// which can be saved: it has no feed, refused Feedora, or links to a feed.
	const [page, setPage] = useState<string | null>(null);
	const [found, setFound] = useState<Found>(null);
	// The pasted URL's problem shows on the field, the refusal in step 1, a
	// later step's below.
	const [urlError, setUrlError] = useState<string | null>(null);
	const [refusal, setRefusal] = useState<string | null>(null);
	const [error, setError] = useState<string | null>(null);
	const [pending, setPending] = useState<Step>(null);
	const [isSlow, setSlow] = useState(false);
	// Answers to a request made before the latest change are dropped.
	const latest = useRef(0);
	const request = useRef<AbortController | null>(null);

	useEffect(() => {
		setSlow(false);
		if (pending === null) return;
		const timer = setTimeout(() => setSlow(true), SLOW_MS);
		return () => clearTimeout(timer);
	}, [pending]);

	const run = async <T,>(
		step: Step,
		send: (signal: AbortSignal) => Promise<T>,
		onError: (message: string, code: string | null) => void,
	): Promise<T | undefined> => {
		const id = ++latest.current;
		request.current?.abort();
		const controller = new AbortController();
		request.current = controller;
		setPending(step);
		setUrlError(null);
		setError(null);
		try {
			const result = await send(controller.signal);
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

	// Stops the preview under way; the address stays, and the field takes
	// the focus from Stop, which goes.
	const paste = useRef<HTMLDivElement>(null);
	const stop = () => {
		latest.current++;
		request.current?.abort();
		setPending(null);
		paste.current?.querySelector("input")?.focus();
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
	// Step 3 is listed while the signed-in browser answers; it reads pages
	// only once no sign-in holds it.
	const browser = useStatusData()?.browser;
	const hasBrowser =
		!editing && (browser === "ready" || browser === "signing_in");
	const isSigningIn = browser === "signing_in";
	// An analysis, once started, shows in the form's body and actions, under
	// the address it reads: the form around it stays as it is.
	const proposal = discovery?.proposal;
	// Back from an analysis, the field takes the focus its view had.
	const isFinding = !!proposal;
	const wasFinding = useRef(false);
	useEffect(() => {
		if (wasFinding.current && !isFinding)
			paste.current?.querySelector("input")?.focus();
		wasFinding.current = isFinding;
	}, [isFinding]);

	const find = async (viaBrowser: boolean) => {
		if (!page) return;
		const proposal = await run(
			viaBrowser ? "browsing" : "finding",
			(signal) =>
				api("post", "/api/sources/discover", {
					body: viaBrowser ? { url: page, via_browser: true } : { url: page },
					signal,
				}),
			setError,
		);
		if (proposal)
			queryClient.setQueryData(DISCOVERY_KEY, { ...discovery, proposal });
	};

	const preview = (pasted: string, signal: AbortSignal) =>
		api("post", "/api/sources/preview", {
			body: { url: pasted, source_id: editing?.id },
			signal,
		});

	const submit = async (event: FormEvent<HTMLFormElement>) => {
		event.preventDefault();
		const form = event.currentTarget;
		const pasted = url.trim();
		if (!pasted || pending === "adding" || pending === "saving") return;
		clear();
		const previewed = await run(
			"previewing",
			(signal) => preview(pasted, signal),
			(message, code) => {
				// A source's address must lead to a feed.
				if (!editing && code === "no_feed_found") {
					setPage(pasted);
					setFound("noFeed");
				} else if (!editing && code === "discussion_thread") {
					// Its post is saved as an article; no step reads a thread.
					setPage(pasted);
					setFound("thread");
				} else if (code === "discussion_thread") {
					// A source's new address: there is no Save here.
					setUrlError(t("error.no_feed_found"));
				} else if (!editing && code === "source_refused") {
					setPage(pasted);
					setFound("refused");
					setRefusal(message);
				} else setUrlError(message);
			},
		);
		if (!previewed) return focusInvalid(form);
		setFound("feed");
		setFeeds(previewed.feeds);
		setSource(previewed.source);
		// A feed's own address is no page to analyze or save.
		if (
			!editing &&
			(previewed.feeds.length > 0 || previewed.source?.url !== pasted)
		)
			setPage(pasted);
	};

	const choose = async (feed: string) => {
		setChosen(feed);
		setSource(null);
		const previewed = await run(
			"choosing",
			(signal) => preview(feed, signal),
			(message) => {
				// Picking the same feed again retries it.
				setChosen(null);
				setError(message);
			},
		);
		if (previewed) setSource(previewed.source);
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
			(message) => {
				setError(message);
				// Its address may have been changed elsewhere: show it.
				if (editing)
					void queryClient.invalidateQueries({ queryKey: SOURCES_KEY });
			},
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
		pending === "adding" ||
		pending === "saving" ||
		pending === "finding" ||
		pending === "browsing";

	const clear = () => {
		setFeeds([]);
		setChosen(null);
		setSource(null);
		setPage(null);
		setFound(null);
		setRefusal(null);
		setUrlError(null);
		setError(null);
	};

	// Any change to the URL starts over.
	const edit = (value: string) => {
		stop();
		setUrl(value);
		clear();
	};

	// Where an analysis is sent: undefined until known, null without a model.
	const sentTo = discovery?.sent_to;
	const canSave = onSaved !== undefined && page !== null;
	const canAnalyze = page !== null && !page.includes(MASK);
	// While a step runs, its number turns into a spinner and the other steps
	// wait. Only Preview can be stopped here: an analysis, once started, shows
	// in place of the form with its own Cancel.
	const running = (step: Step, doing: string) =>
		pending === step ? (
			<p className={styles.meta}>
				{sentences(doing, isSlow && t("addSource.slow"))}
				{step === "previewing" && (
					<>
						{" "}
						<Button variant="link" onPress={stop}>
							{t("addSource.stop")}
						</Button>
					</>
				)}
			</p>
		) : null;
	// Why steps 2 and 3 can't help with a feed's own address.
	const isFeed = found === "feed" && !canAnalyze && (
		<p className={styles.meta}>{t("addSource.step.isFeed")}</p>
	);
	const setUpModel = sentTo === null && (
		<p className={styles.meta}>
			{t("discovery.setUp")}{" "}
			<Link href="/settings#models">{t("settings.models")}</Link>
		</p>
	);
	const sends = sentTo && (
		<p className={styles.meta}>{t("addSource.sends", sentTo)}</p>
	);
	const waits = pending !== null;
	// The one action to take next, whose button is the last of the actions,
	// always at the same place: Preview until it found something, then what
	// goes on from there. A step that can't go on leaves Preview, to try again.
	const next: "preview" | "add" | "find" | "browse" | "save" =
		found === null || pending === "previewing"
			? "preview"
			: found === "feed"
				? "add"
				: found === "noFeed" && canAnalyze && sentTo
					? "find"
					: found === "refused"
						? hasBrowser && canAnalyze && sentTo
							? "browse"
							: "preview"
						: canSave
							? "save"
							: "preview";

	const previewStep = (
		<>
			{/* Always there, so that what it says is announced. */}
			<div role="status" className={styles.status}>
				{running("previewing", t("addSource.looking")) ??
					(found === null && !editing && (
						<p className={styles.meta}>{t("addSource.step.preview")}</p>
					))}
				{found === "noFeed" && (
					<p className={styles.meta}>{t("addSource.noFeed")}</p>
				)}
				{found === "thread" && (
					<p className={styles.meta}>{t("error.discussion_thread")}</p>
				)}
				{found === "refused" && <p className={styles.error}>{refusal}</p>}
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
		</>
	);

	return (
		<form className={styles.form} onSubmit={submit}>
			<div ref={paste}>
				<TextField
					label={t("addSource.url")}
					description={
						<>
							{t("addSource.urlHelp")} <SupportedSitesButton />
						</>
					}
					value={proposal ? proposal.url : url}
					onChange={edit}
					inputMode="url"
					autoComplete="off"
					spellCheck="false"
					autoFocus={autoFocus}
					isDisabled={busy || isFinding}
					isInvalid={urlError !== null}
					errorMessage={urlError ?? undefined}
				/>
			</div>
			{proposal ? (
				<Suspense
					fallback={
						<DialogBody>
							<p className={styles.meta}>{t("savedSearch.loading")}</p>
						</DialogBody>
					}
				>
					<Discovery
						proposal={proposal}
						heading={
							<div className={styles.steps}>
								<StepRow
									as="div"
									number={proposal.via_browser ? 3 : 2}
									name={t(
										proposal.via_browser
											? "discovery.withBrowser"
											: "discovery.find",
									)}
									state={
										proposal.status === "running"
											? "running"
											: proposal.status === "failed"
												? "failed"
												: proposal.confirm
													? "current"
													: "done"
									}
								/>
							</div>
						}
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
			) : (
				<>
					<DialogBody>
						{editing ? (
							previewStep
						) : (
							<ol aria-label={t("addSource.steps")} className={styles.steps}>
								<StepRow
									number={1}
									name={t("addSource.preview")}
									state={
										pending === "previewing"
											? "running"
											: found === "refused"
												? "failed"
												: found
													? "done"
													: "next"
									}
								>
									{previewStep}
								</StepRow>
								<StepRow
									number={2}
									name={t("discovery.find")}
									state={
										pending === "finding"
											? "running"
											: next === "find"
												? "current"
												: found === "refused" || found === "thread"
													? "off"
													: "next"
									}
								>
									<div role="status" className={styles.status}>
										{running("finding", t("discovery.fetching")) ??
											(found === null ? (
												<p className={styles.meta}>
													{t("addSource.step.find")}
												</p>
											) : found === "refused" ? (
												<p className={styles.meta}>
													{t("addSource.step.cannot")}
												</p>
											) : found === "thread" ? (
												<p className={styles.meta}>
													{t("addSource.step.thread")}
												</p>
											) : (
												<>
													{found === "feed" && canAnalyze && (
														<p className={styles.meta}>
															{t("addSource.step.findInstead")}
														</p>
													)}
													{canAnalyze && (setUpModel || sends)}
													{isFeed}
												</>
											))}
									</div>
									{next === "add" && canAnalyze && sentTo && (
										<div className={styles.row}>
											<Button
												variant="link"
												isDisabled={waits}
												onPress={() => void find(false)}
											>
												{t("discovery.find")}
											</Button>
										</div>
									)}
								</StepRow>
								{hasBrowser && (
									<StepRow
										number={3}
										name={t("discovery.withBrowser")}
										state={
											pending === "browsing"
												? "running"
												: next === "browse"
													? "current"
													: found === "thread"
														? "off"
														: "next"
										}
									>
										<div role="status" className={styles.status}>
											{running("browsing", t("discovery.fetching")) ??
												(found === null ? (
													<p className={styles.meta}>
														{t("addSource.step.browser")}
													</p>
												) : found === "thread" ? (
													<p className={styles.meta}>
														{t("addSource.step.thread")}
													</p>
												) : (
													<>
														{isFeed || (
															<p className={styles.meta}>
																{t("addSource.step.browserNow")}
															</p>
														)}
														{canAnalyze &&
															(setUpModel || (found === "refused" && sends))}
														{canAnalyze && isSigningIn && (
															<p className={styles.meta}>
																{t("browser.openHelp")}
															</p>
														)}
													</>
												))}
										</div>
										{canAnalyze && sentTo && found !== "thread" && (
											<div className={styles.row}>
												{next !== "browse" && (
													<Button
														variant="link"
														isDisabled={waits || isSigningIn}
														onPress={() => void find(true)}
													>
														{t("discovery.withBrowser")}
													</Button>
												)}
												<Button
													variant="link"
													isDisabled={waits}
													onPress={() => {
														// The dialog closes first: Done comes back to where it
														// was.
														onCancel?.();
														navigate({ view: "signIn", url: page });
													}}
												>
													{t("discovery.signInFirst")}
												</Button>
											</div>
										)}
									</StepRow>
								)}
							</ol>
						)}
					</DialogBody>
					<div className={styles.foot}>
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
							{canSave && found !== "refused" && next !== "save" && (
								<Button
									isPending={pending === "saving"}
									isDisabled={waits && pending !== "saving"}
									onPress={save}
								>
									{t(
										found === "noFeed"
											? "addSource.savePage"
											: "addSource.saveInstead",
									)}
								</Button>
							)}
							{next === "preview" ? (
								<Button
									type="submit"
									variant="primary"
									isPending={pending === "previewing"}
									isDisabled={busy}
								>
									{t("addSource.preview")}
								</Button>
							) : next === "add" ? (
								<Button
									variant="primary"
									isDisabled={!source || (waits && pending !== "adding")}
									isPending={pending === "adding"}
									onPress={add}
								>
									{t(editing ? "dialog.save" : "addSource.add")}
								</Button>
							) : next === "save" ? (
								<Button
									variant="primary"
									isPending={pending === "saving"}
									isDisabled={waits && pending !== "saving"}
									onPress={save}
								>
									{t("addSource.savePage")}
								</Button>
							) : (
								<Button
									variant="primary"
									isPending={
										pending === (next === "find" ? "finding" : "browsing")
									}
									isDisabled={waits || (next === "browse" && isSigningIn)}
									onPress={() => void find(next === "browse")}
								>
									{t(
										next === "find"
											? "discovery.find"
											: "discovery.withBrowser",
									)}
								</Button>
							)}
						</DialogActions>
					</div>
				</>
			)}
		</form>
	);
}

type StepState = "next" | "current" | "running" | "done" | "failed" | "off";

/** One numbered step: its number (a check once done, a spinner while it
    runs), its name, then what it found or what it is for. */
function StepRow({
	as: Row = "li",
	number,
	name,
	state,
	children,
}: {
	/** Not in a list, as the heading of the step an analysis is. */
	as?: "li" | "div";
	number: number;
	name: string;
	state: StepState;
	children?: ReactNode;
}) {
	return (
		<Row className={styles.step} data-state={state}>
			<span className={styles.number} aria-hidden>
				{state === "done" ? "✓" : state === "failed" ? "!" : number}
			</span>
			<div className={styles.body}>
				<p className={styles.name}>{name}</p>
				{children}
			</div>
		</Row>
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
