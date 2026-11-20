import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../../lib/api";
import type {
	Model,
	ModelSetting,
	ModelSettingChange,
	ModelSettings,
	Provider,
} from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { ComboBox } from "../../ui/ComboBox";
import { Disclosure } from "../../ui/Disclosure";
import { Select } from "../../ui/Select";
import { TextField } from "../../ui/TextField";
import { showToast } from "../../ui/toasts";
import { Group, Row } from "../settings/Rows";
import rows from "../settings/Settings.module.css";
import { isNetworkError } from "../status/status";
import {
	MIN_INPUT_TOKENS,
	matchingModels,
	parseExtraJson,
	parsePrice,
	parseTokens,
	withModel,
} from "./modelSettings";

export const MODELS_KEY = ["ai-models"] as const;
type Kind = keyof ModelSettings;
// The select's choice for no provider: not set up, or for Chat the same as
// Text generation.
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
			if (!isNetworkError(error)) showToast(t("settings.saveFailed"));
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

/** Text generation or Chat: a provider, then its model, limit and
    instructions, with the prices and extra JSON folded away. Chat with no
    provider is the same as Text generation, which hides the rest. */
export function ModelSettingGroup({
	kind,
	setting,
	providers,
	onSave,
}: {
	kind: Exclude<Kind, "speech">;
	setting: ModelSetting;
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
	// A limit under the lowest one can only come from the provider's list:
	// left out, the server fills it in again.
	const { max_input_tokens, ...rest } = setting;
	const kept =
		max_input_tokens < MIN_INPUT_TOKENS ? rest : { ...rest, max_input_tokens };
	const whole = (change: Partial<ModelSettingChange>) =>
		onSave({ ...kept, ...change });

	return (
		<Group title={t(`models.${kind}`)} description={t(`models.${kind}Help`)}>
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
						stored={picked === null ? (setting.model ?? "") : ""}
						onCommit={(model, models) =>
							onSave(
								withModel(
									{ ...setting, provider_id: providerId },
									model,
									models,
								),
							)
						}
					/>
					{picked === null && (
						<>
							<DraftField
								label={t("models.maxInputTokens")}
								description={t("models.maxInputTokensHelp")}
								stored={String(setting.max_input_tokens)}
								inputMode="numeric"
								read={parseTokens}
								error={t("models.maxInputTokensInvalid")}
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
									stored={setting.price_in?.toString() ?? ""}
									inputMode="decimal"
									read={parsePrice}
									error={t("models.priceInvalid")}
									onCommit={(price_in) => whole({ price_in })}
								/>
								<DraftField
									label={t("models.priceOut")}
									description={t("models.priceHelp")}
									stored={setting.price_out?.toString() ?? ""}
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

/** The model: the provider's list from its last test, searched as you type,
    or any name. */
function ModelField({
	providerId,
	stored,
	onCommit,
}: {
	providerId: number;
	stored: string;
	onCommit: (model: string, models: Model[]) => void;
}) {
	const listed = useQuery({
		queryKey: ["providers", providerId, "models"],
		queryFn: ({ signal }) =>
			api("get", "/api/providers/{provider_id}/models", {
				signal,
				path: { provider_id: providerId },
			}),
	});
	const models = listed.data?.models ?? [];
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
}: {
	stored: ModelSetting["extra_json"];
	onCommit: (value: ModelSetting["extra_json"]) => void;
}) {
	const storedText = stored ? JSON.stringify(stored, null, 2) : "";
	const { text, setText, isLeft, leave } = useDraft(storedText);
	const parsed = parseExtraJson(text);
	return (
		<TextField
			label={t("models.extraJson")}
			description={t("models.extraJsonHelp")}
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
				"error" in parsed ? t(`models.extraJson.${parsed.error}`) : undefined
			}
		/>
	);
}
