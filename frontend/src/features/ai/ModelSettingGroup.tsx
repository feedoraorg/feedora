// SPDX-License-Identifier: AGPL-3.0-only

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useLocale } from "react-aria-components";
import { apiUrl } from "../../app/boot";
import { ApiError, api, failure } from "../../lib/api";
import type {
	Model,
	ModelSetting,
	ModelSettingChange,
	ModelSettings,
	Provider,
} from "../../lib/apiTypes";
import { sentences, t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { ComboBox } from "../../ui/ComboBox";
import { Disclosure } from "../../ui/Disclosure";
import { Select } from "../../ui/Select";
import { TextField } from "../../ui/TextField";
import { messageOf } from "../settings/AccountSection";
import { Group, Row } from "../settings/Rows";
import rows from "../settings/Settings.module.css";
import type { Anchor } from "../settings/sections";
import { toastFailure } from "../status/toastFailure";
import {
	isLimitGuessed,
	isOpenRouter,
	MIN_INPUT_TOKENS,
	matchingModels,
	modelsFor,
	parseExtraJson,
	parsePrice,
	parseTokens,
	priceText,
	voicesFor,
	withModel,
	withSpeechModel,
} from "./modelSettings";
import styles from "./Providers.module.css";
import { formatUsd } from "./usage";

const MODELS_KEY = ["ai-models"] as const;
type Kind = Exclude<keyof ModelSettings, "preview_characters">;
const ROUTINGS = ["balanced", "nitro", "floor"] as const;
// The select's choice for no provider: not set up, or for Chat and Feed
// discovery the same as Text generation.
const NONE = "none";

/** The model settings, and their saving: each change replaces the whole
    setting, shown at once and rolled back if it fails. */
export function useModelSettings(onSaved: () => void) {
	const queryClient = useQueryClient();
	const query = useQuery({
		queryKey: MODELS_KEY,
		queryFn: ({ signal }) => api("get", "/api/ai/models", { signal }),
	});
	const save = useMutation({
		mutationKey: MODELS_KEY,
		mutationFn: ({
			kind,
			change,
		}: {
			kind: Kind;
			change: ModelSettingChange;
		}) => api("put", "/api/ai/models/{kind}", { path: { kind }, body: change }),
		onMutate: async ({ kind, change }) => {
			await queryClient.cancelQueries({ queryKey: MODELS_KEY });
			const previous = queryClient.getQueryData<ModelSettings>(MODELS_KEY);
			if (previous) {
				queryClient.setQueryData<ModelSettings>(MODELS_KEY, {
					...previous,
					[kind]: { ...previous[kind], ...change },
				});
			}
			return { previous };
		},
		onError: (error, _, context) => {
			if (context?.previous) {
				queryClient.setQueryData(MODELS_KEY, context.previous);
			}
			toastFailure(error, t("settings.saveFailed"));
			if (queryClient.isMutating({ mutationKey: MODELS_KEY }) === 1) {
				return queryClient.invalidateQueries({ queryKey: MODELS_KEY });
			}
		},
		// The server fills in the limit of a new model: its answer is the
		// setting as stored, unless a later change of the same kind is on its
		// way.
		onSuccess: (stored, { kind }) => {
			const pending = queryClient.isMutating({
				mutationKey: MODELS_KEY,
				predicate: (mutation) =>
					(mutation.state.variables as { kind?: Kind } | undefined)?.kind ===
					kind,
			});
			if (pending === 1) {
				queryClient.setQueryData<ModelSettings>(
					MODELS_KEY,
					(previous) => previous && { ...previous, [kind]: stored },
				);
			}
			onSaved();
		},
	});
	return {
		settings: query.data,
		save: (kind: Kind, change: ModelSettingChange) =>
			save.mutate({ kind, change }),
	};
}

/** Text generation, Chat or Feed discovery: a provider, then its model,
    limit and instructions, with the prices and extra JSON folded away. Chat
    and Feed discovery with no provider are the same as Text generation,
    which hides the rest. Speech
    has a voice and a Preview instead of the limit and instructions, and its
    one price is per 1M characters. */
export function ModelSettingGroup({
	kind,
	anchor,
	setting,
	previewCharacters,
	providers,
	onSave,
}: {
	kind: Kind;
	anchor?: Anchor;
	setting: ModelSetting;
	previewCharacters: number;
	providers: readonly Provider[];
	onSave: (change: ModelSettingChange) => void;
}) {
	// A provider picked waits for its model: the server needs both.
	const [picked, setPicked] = useState<number | null>(null);
	const [stored, setStored] = useState(setting.provider_id);
	if (stored !== setting.provider_id) {
		setStored(setting.provider_id);
		setPicked(null);
	}
	const providerId = picked ?? setting.provider_id;
	const { locale } = useLocale();
	const routes =
		kind !== "speech" &&
		isOpenRouter(
			providers.find((provider) => provider.id === providerId)?.base_url ?? "",
		);
	// A limit under the lowest one can only come from the provider's list:
	// left out, the server fills it in again.
	const { max_input_tokens, ...rest } = setting;
	const kept =
		max_input_tokens < MIN_INPUT_TOKENS ? rest : { ...rest, max_input_tokens };
	// A provider whose base URL left OpenRouter takes no routing mode.
	const whole = (change: Partial<ModelSettingChange>) =>
		onSave({
			...kept,
			...(routes ? {} : { routing: "balanced" as const }),
			...change,
		});

	return (
		<Group
			title={t(`models.${kind}`)}
			description={t(`models.${kind}Help`)}
			anchor={anchor}
		>
			<Row label={t("models.provider")}>
				{(labels) => (
					<Select
						{...labels}
						options={[
							{ id: NONE, label: t(`models.${kind}.none`) },
							...providers.map((provider) => ({
								id: String(provider.id),
								label: provider.name,
							})),
						]}
						value={providerId === null ? NONE : String(providerId)}
						onChange={(id) => {
							if (id === NONE) {
								setPicked(null);
								if (setting.provider_id !== null) onSave({ provider_id: null });
								return;
							}
							const chosen = Number(id);
							setPicked(chosen === setting.provider_id ? null : chosen);
						}}
					/>
				)}
			</Row>
			{providerId !== null && (
				<div className={`${rows.row} ${rows.form}`}>
					<ModelField
						// Another provider lists other models.
						key={providerId}
						providerId={providerId}
						kind={kind}
						stored={picked === null ? (setting.model ?? "") : ""}
						onCommit={(model, models) => {
							// Another provider may not take a routing mode.
							const chosen = {
								...setting,
								provider_id: providerId,
								routing: routes ? setting.routing : ("balanced" as const),
							};
							onSave(
								kind === "speech"
									? withSpeechModel(chosen, model, models)
									: withModel(chosen, model, models),
							);
						}}
					/>
					{picked === null && kind === "speech" && (
						<SpeechFields
							setting={setting}
							previewCharacters={previewCharacters}
							providerId={providerId}
							onSave={whole}
						/>
					)}
					{picked === null && kind !== "speech" && (
						<>
							{routes && (
								<Select
									label={t("models.routing")}
									description={t("models.routingHelp")}
									options={ROUTINGS.map((routing) => ({
										id: routing,
										label: t(`models.routing.${routing}`),
									}))}
									value={setting.routing}
									onChange={(routing) => whole({ routing })}
								/>
							)}
							<LimitField
								setting={setting}
								providerId={providerId}
								onCommit={(max_input_tokens) => whole({ max_input_tokens })}
							/>
							<DraftField
								label={t("models.instructions")}
								description={t("models.instructionsHelp")}
								stored={setting.extra_instructions}
								isMultiline
								read={(text) => text.trim()}
								onCommit={(extra_instructions) => whole({ extra_instructions })}
							/>
							<Disclosure title={t("models.more")}>
								<DraftField
									label={t("models.priceIn")}
									description={t("models.priceHelp")}
									stored={priceText(setting.price_in, locale)}
									inputMode="decimal"
									read={parsePrice}
									error={t("models.priceInvalid")}
									onCommit={(price_in) => whole({ price_in })}
								/>
								<DraftField
									label={t("models.priceOut")}
									description={t("models.priceHelp")}
									stored={priceText(setting.price_out, locale)}
									inputMode="decimal"
									read={parsePrice}
									error={t("models.priceInvalid")}
									onCommit={(price_out) => whole({ price_out })}
								/>
								<ExtraJsonField
									stored={setting.extra_json}
									onCommit={(extra_json) => whole({ extra_json })}
								/>
							</Disclosure>
						</>
					)}
				</div>
			)}
		</Group>
	);
}

/** The max input tokens; the help says when they are only a guess. */
function LimitField({
	setting,
	providerId,
	onCommit,
}: {
	setting: ModelSetting;
	providerId: number;
	onCommit: (limit: number) => void;
}) {
	const listed = useModelList(providerId).data?.models;
	return (
		<DraftField
			label={t("models.maxInputTokens")}
			description={sentences(
				listed &&
					isLimitGuessed(setting, listed) &&
					t("models.maxInputTokensGuess"),
				t("models.maxInputTokensHelp"),
			)}
			stored={String(setting.max_input_tokens)}
			inputMode="numeric"
			read={parseTokens}
			error={t("models.maxInputTokensInvalid")}
			onCommit={onCommit}
		/>
	);
}

/** The voice, the price per 1M characters, the extra JSON and Preview. */
function SpeechFields({
	setting,
	previewCharacters,
	providerId,
	onSave,
}: {
	setting: ModelSetting;
	previewCharacters: number;
	providerId: number;
	onSave: (change: Partial<ModelSettingChange>) => void;
}) {
	const { locale } = useLocale();
	const stored = setting.voice ?? "";
	const { text, setText, isLeft, leave } = useDraft(stored);
	const typed = text.trim().toLowerCase();
	const models = useModelList(providerId).data?.models ?? [];
	const voices = voicesFor(setting.model, models).filter(
		(voice) => text === stored || voice.includes(typed),
	);
	return (
		<>
			<ComboBox
				label={t("models.voice")}
				description={t("models.voiceHelp")}
				options={voices.map((voice) => ({ id: voice, label: voice }))}
				value={text}
				onChange={setText}
				onCommit={(voice) => {
					leave();
					if (voice.trim() && voice.trim() !== stored) {
						onSave({ voice: voice.trim() });
					}
				}}
				isInvalid={isLeft && !text.trim()}
				errorMessage={t("models.voiceMissing")}
			/>
			<SpeechPreview
				// Not while a typed voice is unsaved: the server would speak the
				// stored one.
				isReady={setting.voice !== null && text.trim() === stored}
				characters={previewCharacters}
				price={setting.price_in}
			/>
			<Disclosure title={t("models.more")}>
				<DraftField
					label={t("models.speechPrice")}
					description={t("models.speechPriceHelp")}
					stored={priceText(setting.price_in, locale)}
					inputMode="decimal"
					read={parsePrice}
					error={t("models.priceInvalid")}
					onCommit={(price_in) => onSave({ price_in })}
				/>
				<ExtraJsonField
					isSpeech
					stored={setting.extra_json}
					onCommit={(extra_json) => onSave({ extra_json })}
				/>
			</Disclosure>
		</>
	);
}

/** Preview: the voice saying one sentence of `characters`, paid the first
    time for each provider, model and voice (its cost at `price` per 1M
    characters), then played from the server's copy. One plays at a time. */
function SpeechPreview({
	isReady,
	characters,
	price,
}: {
	isReady: boolean;
	characters: number;
	price: number | null;
}) {
	const { locale } = useLocale();
	const playing = useRef<HTMLAudioElement | null>(null);
	useEffect(() => () => stop(playing.current), []);
	const preview = useMutation({
		mutationFn: async () => {
			const response = await fetch(apiUrl("/api/ai/speech-preview"), {
				method: "POST",
			}).catch(() => {
				throw new ApiError(0, "network_error", t("error.network_error"));
			});
			if (!response.ok) throw await failure(response);
			stop(playing.current);
			const player = new Audio(URL.createObjectURL(await response.blob()));
			playing.current = player;
			player.addEventListener("ended", () => stop(player));
			player.addEventListener("error", () => stop(player));
			// After a slow first preview the press may no longer count as one:
			// a browser that then refuses to play says so here.
			await player.play().catch(() => {
				stop(player);
				throw new Error(t("models.previewBlocked"));
			});
		},
	});
	const count = new Intl.NumberFormat(locale, {
		numberingSystem: "latn",
	}).format(characters);
	const problem =
		preview.isError &&
		(preview.error instanceof ApiError
			? (messageOf(preview.error, locale) ?? t("error.network_error"))
			: preview.error.message);
	return (
		<div className={styles.preview}>
			<Button
				isPending={preview.isPending}
				isDisabled={!isReady}
				onPress={() => preview.mutate()}
			>
				{t("models.preview")}
			</Button>
			<p role="status" className={problem ? styles.problem : rows.help}>
				{problem ||
					(price === null
						? t("models.previewHelp", { count })
						: t("models.previewHelpCost", {
								count,
								cost: formatUsd((characters * price) / 1e6, locale),
							}))}
			</p>
		</div>
	);
}

/** Stops a preview and frees its audio. */
function stop(player: HTMLAudioElement | null) {
	if (!player) return;
	player.pause();
	URL.revokeObjectURL(player.src);
}

/** The model: the provider's list from its last test, searched as you type,
    or any name. */
function ModelField({
	providerId,
	kind,
	stored,
	onCommit,
}: {
	providerId: number;
	kind: Kind;
	stored: string;
	onCommit: (model: string, models: Model[]) => void;
}) {
	const listed = useModelList(providerId);
	const models = modelsFor(listed.data?.models ?? [], kind);
	const { text: value, setText: setValue, isLeft, leave } = useDraft(stored);
	const isMissing = isLeft && !value.trim();
	return (
		<ComboBox
			label={t("models.model")}
			description={
				listed.data && models.length === 0
					? t("models.modelUnlisted")
					: t("models.modelHelp")
			}
			options={matchingModels(models, value === stored ? "" : value).map(
				(model) => ({ id: model.id, label: model.id }),
			)}
			value={value}
			onChange={setValue}
			onCommit={(model) => {
				leave();
				if (!model.trim() || model.trim() === stored) return;
				onCommit(model, models);
			}}
			isInvalid={isMissing}
			errorMessage={t("models.modelMissing")}
			clearLabel={t("models.clearModel")}
		/>
	);
}

/** The provider's model list as its last test kept it. */
function useModelList(providerId: number) {
	return useQuery({
		queryKey: ["providers", providerId, "models"],
		queryFn: ({ signal }) =>
			api("get", "/api/providers/{provider_id}/models", {
				signal,
				path: { provider_id: providerId },
			}),
	});
}

/** What a field shows: the stored text until it is edited, and again once
    the stored value changes; `isLeft` once the field was left since then,
    so an error waits until the typing is done. */
function useDraft(stored: string) {
	const [text, setText] = useState(stored);
	const [shown, setShown] = useState(stored);
	const [isLeft, setLeft] = useState(false);
	if (shown !== stored) {
		setShown(stored);
		setText(stored);
		setLeft(false);
	}
	return { text, setText, isLeft, leave: () => setLeft(true) };
}

/** A text field saved when it is left with a value `read` accepts, other
    than the stored one; another shows `error` once the field is left, until
    it is fixed. It shows the stored value again after each save, or when a
    save fails. */
function DraftField<T>({
	stored,
	read,
	error,
	onCommit,
	...props
}: {
	label: string;
	description: string;
	stored: string;
	read: (text: string) => T | undefined;
	error?: string;
	onCommit: (value: T) => void;
	inputMode?: "numeric" | "decimal";
	isMultiline?: boolean;
}) {
	const { text, setText, isLeft, leave } = useDraft(stored);
	const value = read(text);
	const isInvalid =
		error !== undefined && isLeft && text !== stored && value === undefined;
	return (
		<TextField
			{...props}
			value={text}
			onChange={setText}
			onBlur={() => {
				leave();
				if (value !== undefined && value !== read(stored)) onCommit(value);
			}}
			spellCheck="false"
			autoComplete="off"
			isInvalid={isInvalid}
			errorMessage={error}
		/>
	);
}

function ExtraJsonField({
	stored,
	onCommit,
	isSpeech = false,
}: {
	isSpeech?: boolean;
	stored: ModelSetting["extra_json"];
	onCommit: (value: ModelSetting["extra_json"]) => void;
}) {
	const storedText = stored ? JSON.stringify(stored, null, 2) : "";
	const { text, setText, isLeft, leave } = useDraft(storedText);
	const parsed = parseExtraJson(text, isSpeech);
	return (
		<TextField
			label={t("models.extraJson")}
			description={t(
				isSpeech ? "models.speechJsonHelp" : "models.extraJsonHelp",
			)}
			isMultiline
			value={text}
			onChange={setText}
			onBlur={() => {
				leave();
				if (
					"value" in parsed &&
					JSON.stringify(parsed.value) !== JSON.stringify(stored)
				) {
					onCommit(parsed.value);
				}
			}}
			spellCheck="false"
			autoComplete="off"
			isInvalid={isLeft && "error" in parsed}
			errorMessage={
				"error" in parsed
					? t(
							parsed.error === "reserved" && isSpeech
								? "models.extraJson.speechReserved"
								: `models.extraJson.${parsed.error}`,
						)
					: undefined
			}
		/>
	);
}
