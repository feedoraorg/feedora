import { useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useRef, useState } from "react";
import { ApiError, api } from "../../lib/api";
import type { FeedChoice, Source, SourcePreview } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { DialogActions } from "../../ui/Dialog";
import { RadioGroup } from "../../ui/RadioGroup";
import { TextField } from "../../ui/TextField";
import { STATUS_KEY } from "../status/status";
import styles from "./AddSourceForm.module.css";
import { SourceIcon } from "./SourceIcon";
import { MASK, SOURCES_KEY } from "./sources";

export type AddSourceFormProps = {
	/** Runs once the source is added; the form is then empty again. */
	onAdded: (source: Source) => void;
	/** Shown before Add, as in a dialog. */
	onCancel?: () => void;
	autoFocus?: boolean;
	/** Gives this source the previewed URL instead of adding one, with Save
	    in place of Add. */
	source?: Source;
};

type Step = "previewing" | "choosing" | "adding" | null;

/** Paste → preview (kind, title, icon, the last headlines, or the feeds of a
    page to pick from) → Add. Nothing is stored before Add. */
export function AddSourceForm({
	onAdded,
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
	// The pasted URL's problem shows on the field, a later step's below.
	const [urlError, setUrlError] = useState<string | null>(null);
	const [error, setError] = useState<string | null>(null);
	const [pending, setPending] = useState<Step>(null);
	// Answers to a request made before the latest change are dropped.
	const latest = useRef(0);

	const run = async <T,>(
		step: Step,
		request: () => Promise<T>,
		onError: (message: string) => void,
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
				onError(
					failure instanceof ApiError ? failure.message : t("error.unknown"),
				);
			}
			return undefined;
		} finally {
			if (id === latest.current) setPending(null);
		}
	};

	const preview = (pasted: string) =>
		api("post", "/api/sources/preview", {
			body: { url: pasted, source_id: editing?.id },
		});

	const submit = async (event: FormEvent<HTMLFormElement>) => {
		event.preventDefault();
		const pasted = url.trim();
		if (!pasted || pending === "adding") return;
		setFeeds([]);
		setChosen(null);
		setSource(null);
		const found = await run("previewing", () => preview(pasted), setUrlError);
		if (!found) return;
		setFeeds(found.feeds);
		setSource(found.source);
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

	// Any change to the URL starts over.
	const edit = (value: string) => {
		latest.current++;
		setUrl(value);
		setFeeds([]);
		setChosen(null);
		setSource(null);
		setUrlError(null);
		setError(null);
		setPending(null);
	};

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
					autoFocus={autoFocus}
					isDisabled={pending === "adding"}
					isInvalid={urlError !== null}
					errorMessage={urlError ?? undefined}
				/>
				<Button
					type="submit"
					isPending={pending === "previewing"}
					isDisabled={pending === "adding"}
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
						isDisabled={pending === "choosing" || pending === "adding"}
					/>
					<p role="status" className={styles.meta}>
						{pending === "choosing" && t("addSource.loading")}
					</p>
				</div>
			)}
			{source && <Preview source={source} />}
			{error && (
				<p role="alert" className={styles.error}>
					{error}
				</p>
			)}
			<DialogActions>
				{onCancel && (
					<Button onPress={onCancel} isDisabled={pending === "adding"}>
						{t("dialog.cancel")}
					</Button>
				)}
				<Button
					variant="primary"
					isDisabled={!source}
					isPending={pending === "adding"}
					onPress={add}
				>
					{t(editing ? "addSource.save" : "addSource.add")}
				</Button>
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
