import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import { navigate } from "../../app/router";
import { ApiError, api, problemMessage } from "../../lib/api";
import type {
	Latest,
	Proposal,
	ProposedFeed,
	SavedPage,
	Source,
} from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { timeAgo } from "../../lib/time";
import { Button } from "../../ui/Button";
import { DialogActions, DialogBody } from "../../ui/Dialog";
import { Disclosure } from "../../ui/Disclosure";
import { TextField } from "../../ui/TextField";
import { formatUsd } from "../ai/usage";
import { savePage } from "../pages/saved";
import { MASK, SOURCES_KEY } from "../sources/sources";
import { STATUS_KEY } from "../status/status";
import { useStatus } from "../status/useStatus";
import { SetupLinks } from "../summary/SummaryCard";
import { sizeLabel } from "../summary/summary";
import styles from "./Discovery.module.css";
import {
	contentLine,
	DISCOVERY_KEY,
	foundLine,
	undatedLine,
} from "./discovery";

type Props = {
	proposal: Proposal;
	/** Shown first, in place of the page's address, where the address shows
	    above already. */
	heading?: ReactNode;
	onAdded: (source: Source) => void;
	/** Runs once the page is saved as an article instead; without it, the
	    page can't be saved from here. */
	onSaved?: (saved: SavedPage) => void;
	onClose?: () => void;
	/** Runs once the proposal is dismissed, or its analysis stopped. */
	onDismissed?: () => void;
};

const RULES = [
	"item",
	"link",
	"title",
	"date",
	"author",
	"summary",
	"comments",
	"next",
] as const;

/** An analysis of a page without a feed: how it goes, then a card for each
    list of articles it found, to add as a source. The analysis of a source's
    page (`source_id`) gives the source new rules instead: its cards have no
    name, and the proposal is that page's alone. */
export function Discovery({
	proposal,
	heading,
	onAdded,
	onSaved,
	onClose,
	onDismissed,
}: Props) {
	const again = proposal.source_id !== null;
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const others = useId();
	// It takes the place of the form, whose focused button is gone.
	const view = useRef<HTMLDivElement>(null);
	useEffect(() => view.current?.focus(), []);
	const show = (latest: Proposal | null) =>
		queryClient.setQueryData<Latest>(
			DISCOVERY_KEY,
			(old) => old && { ...old, proposal: latest },
		);
	const refresh = () =>
		queryClient.invalidateQueries({ queryKey: DISCOVERY_KEY });
	// Only starts the analysis, which runs on in the background.
	const start = useMutation({
		mutationFn: (body: {
			url?: string;
			confirmed?: boolean;
			via_browser?: boolean;
		}) =>
			api("post", "/api/sources/discover", {
				body: body.url ? body : { ...body, proposal_id: proposal.id },
			}),
		networkMode: "always",
		// Each step starts without the problem of the one before.
		onMutate: () => {
			dismiss.reset();
			save.reset();
		},
		onSuccess: show,
	});
	// The whole proposal, or one of its lists.
	const dismiss = useMutation({
		mutationFn: (feed?: string) =>
			api("delete", "/api/sources/discover/{proposal_id}", {
				path: { proposal_id: proposal.id },
				query: { feed },
			}),
		networkMode: "always",
		onMutate: () => {
			start.reset();
			save.reset();
		},
		onSuccess: (_, feed) => {
			if (feed !== undefined) return void refresh();
			show(null);
			onDismissed?.();
		},
	});
	const save = useMutation({
		mutationFn: () => savePage(queryClient, proposal.url),
		networkMode: "always",
		onMutate: () => {
			start.reset();
			dismiss.reset();
		},
		onSuccess: (saved) => {
			dismiss.mutate(undefined);
			onSaved?.(saved);
		},
	});
	const failed = start.error ?? dismiss.error ?? save.error;
	const refused =
		failed instanceof ApiError
			? { message: failed.message, code: failed.code ?? "" }
			: failed
				? { message: t("error.unknown"), code: "" }
				: null;
	const error =
		refused ??
		(proposal.error && {
			message:
				(proposal.via_browser && browserProblem(proposal.error.code)) ||
				problemMessage(
					proposal.error.code,
					proposal.error.detail,
					proposal.error.said,
				),
			code: proposal.error.code,
		});
	// A page that asks to sign in, or is built in the browser, can be read
	// through the signed-in browser while it is ready.
	const browserReady = useStatus().data?.browser === "ready";
	const withBrowser =
		browserReady &&
		!proposal.via_browser &&
		proposal.status === "failed" &&
		(error?.code === "needs_sign_in" || error?.code === "page_needs_browser");
	const next = proposal.confirm
		? ({ label: "discovery.find", body: { confirmed: true } } as const)
		: withBrowser
			? ({
					label: "discovery.withBrowser",
					body: { via_browser: true },
				} as const)
			: proposal.status === "failed"
				? ({ label: "summary.retry", body: {} } as const)
				: null;
	const result = proposal.result;
	const feeds = result?.feeds ?? [];
	const isBusy = start.isPending || dismiss.isPending || save.isPending;
	const isRunning = proposal.status === "running";
	// An address shown with its password or key hidden can't be sent back.
	const saveInstead = onSaved && !proposal.url.includes(MASK) && (
		<Button isPending={save.isPending} onPress={() => save.mutate()}>
			{t("addSource.savePage")}
		</Button>
	);

	return (
		<>
			<DialogBody>
				<div className={styles.discovery} ref={view} tabIndex={-1}>
					{heading ?? (
						<p className={styles.help} dir="ltr">
							{proposal.url}
						</p>
					)}
					{/* Always there, so that what it says is announced. */}
					<p role="status" className={styles.help}>
						{isRunning &&
							t(
								proposal.step === "analyzing"
									? "discovery.analyzing"
									: proposal.step === "waiting"
										? "discovery.waiting"
										: "discovery.fetching",
							)}
						{result && feeds.length === 0 && t("discovery.none")}
					</p>
					{proposal.confirm && (
						<p className={styles.failure}>
							{t("discovery.big", {
								size: sizeLabel(proposal.confirm, locale),
							})}
						</p>
					)}
					{error && (
						<div className={styles.bar}>
							<p role="alert" className={styles.failure}>
								{error.message}
								<SetupLinks code={error.code} />
							</p>

							{/* An address shown with its password hidden can't be opened. */}
							{withBrowser &&
								error.code === "needs_sign_in" &&
								!proposal.url.includes(MASK) && (
									<Button
										onPress={() => {
											// The dialog closes first: Done comes back to where it was.
											onClose?.();
											navigate({ view: "signIn", url: proposal.url });
										}}
									>
										{t("discovery.signInFirst")}
									</Button>
								)}
							{proposal.status === "failed" && withBrowser && (
								<Button
									isDisabled={start.isPending}
									onPress={() => start.mutate({})}
								>
									{t("summary.retry")}
								</Button>
							)}
						</div>
					)}
					{feeds.length > 0 && (
						<ul className={styles.cards}>
							{feeds.map((feed) => (
								<li key={feed.id}>
									<Card
										proposal={proposal}
										feed={feed}
										isDisabled={isBusy}
										onAdded={(source) => {
											// The proposal goes on without this list, unless it
											// was for a source, which has its rules now.
											if (again || feeds.length === 1) show(null);
											else void refresh();
											onAdded(source);
										}}
										onDismiss={() => dismiss.mutate(feed.id)}
									/>
								</li>
							))}
						</ul>
					)}
					{result && result.other.length > 0 && !again && (
						<section aria-labelledby={others}>
							<p id={others} className={styles.help}>
								{t("discovery.others")}
							</p>
							<ul className={styles.others}>
								{result.other.map((url) => (
									<li key={url}>
										<Button
											variant="quiet"
											isDisabled={isBusy || url.includes(MASK)}
											onPress={() => start.mutate({ url })}
										>
											<span dir="ltr">{url}</span>
										</Button>
									</li>
								))}
							</ul>
						</section>
					)}
					{result && result.tokens > 0 && (
						<p className={styles.help}>
							{result.cost === null
								? t("suggestions.used", {
										tokens: result.tokens.toLocaleString(locale),
									})
								: t("suggestions.usedCost", {
										tokens: result.tokens.toLocaleString(locale),
										cost: formatUsd(result.cost, locale),
									})}
						</p>
					)}
				</div>
			</DialogBody>
			<DialogActions>
				{onClose && <Button onPress={onClose}>{t("dialog.close")}</Button>}
				{!isRunning && (feeds.length === 0 || error) && saveInstead}
				<Button
					isPending={dismiss.isPending}
					onPress={() => dismiss.mutate(undefined)}
				>
					{t(isRunning || again ? "dialog.cancel" : "discovery.another")}
				</Button>
				{/* The action that goes on from here, last as in the form. */}
				{next && (
					<Button
						variant="primary"
						isPending={start.isPending}
						onPress={() => start.mutate(next.body)}
					>
						{t(next.label)}
					</Button>
				)}
			</DialogActions>
		</>
	);
}

/** One list of articles: its name to change, what the rules found on the
    page, and Add or Dismiss. */
function Card({
	proposal,
	feed,
	isDisabled,
	onAdded,
	onDismiss,
}: {
	proposal: Proposal;
	feed: ProposedFeed;
	/** While another step is under way. */
	isDisabled: boolean;
	onAdded: (source: Source) => void;
	onDismiss: () => void;
}) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const timeZone = useStatus().data?.time_zone ?? "UTC";
	const found = useId();
	const again = proposal.source_id !== null;
	const [name, setName] = useState(feed.name);
	const add = useMutation({
		mutationFn: () =>
			api("post", "/api/sources/discover/{proposal_id}/add", {
				path: { proposal_id: proposal.id },
				// A source analyzed again keeps its name.
				body: again ? { feed: feed.id } : { feed: feed.id, name },
			}),
		networkMode: "always",
		onSuccess: (source) => {
			void queryClient.invalidateQueries({ queryKey: SOURCES_KEY });
			void queryClient.invalidateQueries({ queryKey: STATUS_KEY });
			onAdded(source);
		},
	});
	const now = Date.now();
	// A source analyzed again keeps the articles it has.
	const undated = again ? null : undatedLine(feed, locale);
	return (
		<article className={styles.card} aria-describedby={found}>
			{!again && !feed.source && (
				<TextField
					label={t("sourceDetails.name")}
					value={name}
					onChange={setName}
					isDisabled={add.isPending}
				/>
			)}
			<p className={styles.help} dir="auto">
				{feed.pattern}
			</p>
			<p id={found}>{foundLine(feed, locale)}</p>
			{undated && <p className={styles.help}>{undated}</p>}
			<ul className={styles.headlines}>
				{feed.headlines.map((headline) => (
					<li key={headline.url}>
						<span dir="auto">{headline.title}</span>
						{headline.published_at && (
							<span className={styles.date}>
								{timeAgo(headline.published_at, now, timeZone, locale)}
							</span>
						)}
					</li>
				))}
			</ul>
			{feed.untitled ? (
				<p className={styles.help}>
					{plural("discovery.untitled", feed.untitled, {
						count: feed.untitled.toLocaleString(locale),
					})}
				</p>
			) : null}
			{proposal.result?.via_browser && (
				<p className={styles.help}>{t("discovery.viaBrowser")}</p>
			)}
			<p className={styles.help}>
				{proposal.result?.via_browser
					? t("discovery.content.feed")
					: contentLine(feed.samples)}
			</p>
			<Disclosure title={t("discovery.rules")}>
				<dl className={styles.rules}>
					{RULES.filter((rule) => feed.rules[rule]).map((rule) => (
						<div key={rule} className={styles.rule}>
							<dt>{rule}</dt>
							<dd dir="ltr">{feed.rules[rule]}</dd>
						</div>
					))}
				</dl>
			</Disclosure>
			{add.error && (
				<p role="alert" className={styles.failure}>
					{add.error instanceof ApiError
						? add.error.message
						: t("error.unknown")}
				</p>
			)}
			<div className={styles.bar}>
				{feed.source ? (
					// Add would refuse it: the list is read already.
					<p className={styles.help} dir="auto">
						{t("discovery.known", { title: feed.source.title })}
					</p>
				) : (
					<Button
						variant="primary"
						isDisabled={(!again && !name.trim()) || isDisabled}
						isPending={add.isPending}
						onPress={() => add.mutate()}
					>
						{t(again ? "discovery.replace" : "addSource.add")}
					</Button>
				)}
				<Button isDisabled={add.isPending || isDisabled} onPress={onDismiss}>
					{t("suggestion.dismiss")}
				</Button>
			</div>
		</article>
	);
}

/** What a problem means once the page was read through the signed-in
    browser too: the general message says Feedora can't do what it just did. */
function browserProblem(code: string): string | null {
	switch (code) {
		case "page_needs_browser":
			return t("discovery.browserNoList");
		case "needs_sign_in":
			return t("discovery.browserSignIn");
		case "source_refused":
			return t("discovery.browserRefused");
		default:
			return null;
	}
}
