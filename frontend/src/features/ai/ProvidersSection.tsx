// SPDX-License-Identifier: AGPL-3.0-only

import {
	queryOptions,
	useMutation,
	useQuery,
	useQueryClient,
} from "@tanstack/react-query";
import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import { ApiError, api } from "../../lib/api";
import type { Provider } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import {
	Dialog,
	DialogActions,
	DialogQuestion,
	DialogTrigger,
} from "../../ui/Dialog";
import { focusInvalid } from "../../ui/focusInvalid";
import { Link } from "../../ui/Link";
import { Select } from "../../ui/Select";
import { TextField } from "../../ui/TextField";
import { FormError, messageOf } from "../settings/AccountSection";
import { Group } from "../settings/Rows";
import settings from "../settings/Settings.module.css";
import styles from "./Providers.module.css";
import {
	hostRange,
	inUseMessage,
	isSameServer,
	keyLabel,
	PRESET_GROUPS,
	presetOf,
	urlProblem,
} from "./providers";

const PROVIDERS_KEY = ["providers"] as const;

/** Every provider, by name. */
export function useProviders() {
	return useQuery({
		queryKey: PROVIDERS_KEY,
		queryFn: ({ signal }) => api("get", "/api/providers", { signal }),
	});
}

/** A provider's connection test, which lists its models for the model
    settings to offer. It runs when asked: by Test connection, and at once
    for a new provider or a new address or key (product §9). */
const testOf = (id: number) =>
	queryOptions({
		queryKey: ["provider-test", id],
		queryFn: () =>
			api("post", "/api/providers/{provider_id}/test", {
				path: { provider_id: id },
			}),
		enabled: false,
		retry: false,
		networkMode: "always",
	});

/** The AI providers, each with Test connection, Edit and Delete, and Add. */
export function ProvidersSection() {
	const providers = useProviders();
	const queryClient = useQueryClient();
	// Once a deleted provider's card is gone, with its dialog and the button
	// the dialog would give the focus back to, the focus goes to Add provider.
	const addId = useId();
	const [deletes, setDeletes] = useState(0);
	const count = providers.data?.length;
	useEffect(() => {
		if (deletes === 0 || count === undefined) return;
		let frame = requestAnimationFrame(() => {
			frame = requestAnimationFrame(() => {
				if (document.activeElement === document.body) {
					document.getElementById(addId)?.focus();
				}
			});
		});
		return () => cancelAnimationFrame(frame);
	}, [deletes, count, addId]);
	if (!providers.data) {
		return (
			providers.isError && (
				<div className={settings.failed}>
					<p>{providers.error.message}</p>
					<Button onPress={() => void providers.refetch()}>
						{t("list.retry")}
					</Button>
				</div>
			)
		);
	}
	return (
		<Group
			title={t("settings.providers")}
			description={t("providers.description")}
			anchor="providers"
			isCards
		>
			{providers.data.length === 0 ? (
				<p className={settings.help}>{t("providers.empty")}</p>
			) : (
				<ul className={styles.list}>
					{providers.data.map((provider) => (
						<ProviderCard
							key={provider.id}
							provider={provider}
							onDeleted={() => setDeletes((n) => n + 1)}
						/>
					))}
				</ul>
			)}
			{/* A card's width, the button its own. */}
			<div>
				<DialogTrigger>
					<Button id={addId}>{t("providers.add")}</Button>
					<Dialog title={t("providers.add")}>
						{(close) => (
							<ProviderForm
								onDone={({ id }) => {
									close();
									// Its card shows the result; a failure too.
									void queryClient.prefetchQuery(testOf(id));
								}}
								onCancel={close}
							/>
						)}
					</Dialog>
				</DialogTrigger>
			</div>
		</Group>
	);
}

function ProviderCard({
	provider,
	onDeleted,
}: {
	provider: Provider;
	onDeleted: () => void;
}) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const id = useId();
	const test = useQuery(testOf(provider.id));
	const remove = useMutation({
		mutationFn: () =>
			api("delete", "/api/providers/{provider_id}", {
				path: { provider_id: provider.id },
			}),
		// Newly in use, or already gone: either way the list has changed.
		onError: () => queryClient.invalidateQueries({ queryKey: PROVIDERS_KEY }),
		onSuccess: async () => {
			queryClient.removeQueries(testOf(provider.id));
			await queryClient.invalidateQueries({ queryKey: PROVIDERS_KEY });
			onDeleted();
		},
	});
	const removeError =
		remove.error instanceof ApiError &&
		remove.error.code === "provider_in_use" &&
		provider.used_by.length > 0
			? inUseMessage(provider.used_by, locale)
			: remove.isError && messageOf(remove.error, locale);
	const tested = test.isError
		? messageOf(test.error, locale)
		: test.data &&
			plural("providers.models", test.data.models, {
				count: new Intl.NumberFormat(locale).format(test.data.models),
			});

	return (
		<li className={`${settings.card} ${styles.provider}`}>
			<div className={settings.text}>
				<h3 id={id} className={settings.label}>
					{provider.name}
				</h3>
				<p className={`${settings.help} ${styles.url}`}>{provider.base_url}</p>
				<p className={provider.needs_key ? styles.problem : settings.help}>
					{keyLabel(provider)}
				</p>
				<p
					role="status"
					className={test.isError ? styles.problem : settings.help}
				>
					{!test.isFetching && tested}
					{!test.isFetching && test.isSuccess && (
						<>
							{" · "}
							<Link href="/settings#models">{t("settings.models")}</Link>
						</>
					)}
				</p>
			</div>
			<div className={styles.actions}>
				<Button
					isPending={test.isFetching}
					onPress={() => void test.refetch()}
					aria-describedby={id}
				>
					{t("providers.test")}
				</Button>
				<DialogTrigger>
					<Button aria-describedby={id}>{t("providers.edit")}</Button>
					<Dialog title={t("providers.editTitle", { name: provider.name })}>
						{(close) => (
							<ProviderForm
								provider={provider}
								onDone={(_, isChanged) => {
									close();
									// A new address or key needs a new test.
									if (isChanged) void test.refetch();
								}}
								onCancel={close}
							/>
						)}
					</Dialog>
				</DialogTrigger>
				<DialogTrigger onOpenChange={() => remove.reset()}>
					<Button aria-describedby={id}>{t("providers.delete")}</Button>
					<Dialog
						title={t("providers.deleteTitle", { name: provider.name })}
						role="alertdialog"
					>
						{(close) => (
							<>
								<DialogQuestion>{t("providers.deleteText")}</DialogQuestion>
								{removeError && <FormError>{removeError}</FormError>}
								<DialogActions>
									<Button onPress={close}>{t("dialog.cancel")}</Button>
									<Button
										variant="danger"
										isPending={remove.isPending}
										onPress={() => remove.mutate()}
									>
										{t("providers.delete")}
									</Button>
								</DialogActions>
							</>
						)}
					</Dialog>
				</DialogTrigger>
			</div>
		</li>
	);
}

// How long after a preset is picked the select's returning focus moves on.
const HOST_WAIT = 1000;

/** Focuses the base URL field `id` with its `<host>` selected, if it has one. */
function selectHost(id: string) {
	const input = document.getElementById(id);
	if (!(input instanceof HTMLInputElement)) return;
	const range = hostRange(input.value);
	if (!range) return;
	input.focus();
	input.setSelectionRange(...range);
}

// A stored key stays unless it is replaced or removed.
type KeyChange = "keep" | "replace" | "remove";

/** Adds a provider, or edits `provider`. A preset fills the name and the base
    URL; the key is write-only. */
function ProviderForm({
	provider,
	onDone,
	onCancel,
}: {
	provider?: Provider;
	/** Runs once saved; `isChanged`: with another address or key. */
	onDone: (saved: Provider, isChanged: boolean) => void;
	onCancel: () => void;
}) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const urlId = useId();
	const [preset, setPreset] = useState<string | null>(null);
	const [opened] = useState(provider);
	const [name, setName] = useState(provider?.name ?? "");
	const [baseUrl, setBaseUrl] = useState(provider?.base_url ?? "");
	const [key, setKey] = useState("");
	// A stored key, even one to re-enter, stays until replaced or removed.
	const hasKey = provider?.key_last4 != null || Boolean(provider?.needs_key);
	const [keyChange, setKeyChange] = useState<KeyChange>(
		hasKey ? "keep" : "replace",
	);
	// The stored key is only for its own server: the server drops it when the
	// address moves to another, so the new one's is asked for.
	const asksNewKey =
		hasKey &&
		keyChange !== "remove" &&
		!isSameServer(provider?.base_url ?? "", baseUrl);
	const showsKeyField = keyChange === "replace" || asksNewKey;
	// Field errors show once the form was sent.
	const [sent, setSent] = useState(false);
	// A Local preset leaves `<host>` selected in the base URL, for typing. The
	// select gives the focus back to its button once its list has closed, on a
	// touch screen a while later: that focus moves on to the host too.
	const [hostPicks, setHostPicks] = useState(0);
	const hostPending = useRef(false);
	const presetRef = useRef<HTMLDivElement>(null);
	useEffect(() => {
		const preset = presetRef.current;
		if (!preset) return;
		// A native listener: React's focus events also come from the select's
		// list, which is in a portal outside this element.
		const onFocusIn = () => {
			if (!hostPending.current) return;
			hostPending.current = false;
			selectHost(urlId);
		};
		preset.addEventListener("focusin", onFocusIn);
		return () => preset.removeEventListener("focusin", onFocusIn);
	}, [urlId]);
	useEffect(() => {
		if (hostPicks === 0) return;
		const frame = requestAnimationFrame(() => selectHost(urlId));
		const timer = setTimeout(() => {
			hostPending.current = false;
		}, HOST_WAIT);
		return () => {
			cancelAnimationFrame(frame);
			clearTimeout(timer);
		};
	}, [hostPicks, urlId]);

	const save = useMutation({
		mutationFn: async () => {
			const api_key = showsKeyField && key.trim() ? key : undefined;
			if (!provider) {
				return api("post", "/api/providers", {
					body: { name, base_url: baseUrl, api_key },
				});
			}
			const path = { provider_id: provider.id };
			const saved = await api("patch", "/api/providers/{provider_id}", {
				path,
				// Only what the user changed, which leaves what another device saved
				// meanwhile; a key goes with the address it was typed for.
				body: {
					name: name === opened?.name ? undefined : name,
					base_url:
						api_key || baseUrl !== opened?.base_url ? baseUrl : undefined,
					api_key,
				},
			});
			return keyChange === "remove"
				? api("delete", "/api/providers/{provider_id}/key", { path })
				: saved;
		},
		onSuccess: (saved) =>
			onDone(
				saved,
				baseUrl !== provider?.base_url ||
					keyChange === "remove" ||
					(keyChange === "replace" && key.trim() !== ""),
			),
		// Also after a change whose key removal then failed.
		onSettled: () => queryClient.invalidateQueries({ queryKey: PROVIDERS_KEY }),
	});
	const nameError = sent && !name.trim() ? t("providers.nameMissing") : null;
	const problem = sent ? urlProblem(baseUrl) : null;
	const urlError = problem && t(`providers.url.${problem}`);
	// The server checks the base URL further than urlProblem().
	const error =
		save.error instanceof ApiError && save.error.code === "validation_error"
			? t("providers.urlInvalid")
			: save.isError
				? messageOf(save.error, locale)
				: null;

	const submit = (event: FormEvent<HTMLFormElement>) => {
		event.preventDefault();
		setSent(true);
		focusInvalid(event.currentTarget);
		if (save.isPending || !name.trim() || urlProblem(baseUrl)) return;
		save.mutate();
	};
	const edited = (set: (value: string) => void) => (value: string) => {
		set(value);
		save.reset();
	};

	return (
		<form className={settings.form} onSubmit={submit} noValidate>
			{!provider && (
				<div ref={presetRef} className={settings.form}>
					<Select
						label={t("providers.preset")}
						description={t("providers.presetHelp")}
						placeholder={t("providers.custom")}
						groups={PRESET_GROUPS.map((group) => ({
							id: group.id,
							label: t(`providers.group.${group.id}`),
							options: group.presets.map((preset) => ({
								id: preset.id,
								label: preset.name || t("providers.custom"),
							})),
						}))}
						value={preset}
						onChange={(id) => {
							const picked = presetOf(id);
							if (!picked) return;
							setPreset(id);
							setName(picked.name);
							setBaseUrl(picked.baseUrl);
							save.reset();
							if (hostRange(picked.baseUrl)) {
								hostPending.current = true;
								setHostPicks((n) => n + 1);
							}
						}}
					/>
				</div>
			)}
			<TextField
				label={t("providers.name")}
				value={name}
				onChange={edited(setName)}
				autoComplete="off"
				autoFocus={Boolean(provider)}
				isInvalid={nameError !== null}
				errorMessage={nameError ?? undefined}
			/>
			<TextField
				id={urlId}
				label={t("providers.baseUrl")}
				description={t("providers.baseUrlHelp")}
				type="url"
				inputMode="url"
				value={baseUrl}
				onChange={edited(setBaseUrl)}
				autoComplete="off"
				spellCheck="false"
				isInvalid={urlError !== null}
				errorMessage={urlError ?? undefined}
			/>
			{showsKeyField ? (
				<TextField
					label={t("providers.apiKey")}
					description={t(
						asksNewKey ? "providers.newServerKey" : "providers.apiKeyHelp",
					)}
					type="password"
					value={key}
					onChange={edited(setKey)}
					autoComplete="new-password"
					spellCheck="false"
					// Focused when Replace was pressed.
					autoFocus={hasKey && keyChange === "replace"}
				/>
			) : (
				<StoredKey
					label={
						keyChange === "remove"
							? t("providers.keyRemoved")
							: keyLabel({
									key_last4: provider?.key_last4 ?? null,
									needs_key: Boolean(provider?.needs_key),
								})
					}
					isRemoved={keyChange === "remove"}
					onChange={setKeyChange}
				/>
			)}
			{error && <FormError>{error}</FormError>}
			<DialogActions>
				<Button onPress={onCancel}>{t("dialog.cancel")}</Button>
				<Button type="submit" variant="primary" isPending={save.isPending}>
					{provider ? t("dialog.save") : t("providers.add")}
				</Button>
			</DialogActions>
		</form>
	);
}

/** The stored key, shown only by its last characters, with Replace and
    Remove, which Keep key undoes. */
function StoredKey({
	label,
	isRemoved,
	onChange,
}: {
	label: string;
	isRemoved: boolean;
	onChange: (change: KeyChange) => void;
}) {
	return (
		<fieldset className={styles.storedKey}>
			<legend className={styles.keyLabel}>{t("providers.apiKey")}</legend>
			<span role="status" className={settings.value}>
				{label}
			</span>
			<span className={styles.keyActions}>
				{!isRemoved && (
					<Button onPress={() => onChange("replace")}>
						{t("providers.replaceKey")}
					</Button>
				)}
				{/* One button in one place, so that it keeps the focus. */}
				<Button onPress={() => onChange(isRemoved ? "keep" : "remove")}>
					{isRemoved ? t("providers.keepKey") : t("providers.removeKey")}
				</Button>
			</span>
		</fieldset>
	);
}
