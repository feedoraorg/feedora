// SPDX-License-Identifier: AGPL-3.0-only

import { useState } from "react";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import { Select } from "../../ui/Select";
import { TextField } from "../../ui/TextField";
import { languageOf, outputLanguageOptions } from "../ai/outputLanguage";
import { languageName } from "../summary/summary";
import styles from "./Translation.module.css";
import {
	firstChoice,
	isOwn,
	pickedLanguage,
	rememberLanguage,
} from "./translation";
import type { Target } from "./useTranslate";

/** Translate to…: the AI output language's list (its 20 languages and Other
    language…), the last one picked on this device, else `preset`, chosen,
    but never the article's own language `own`: Translate waits for another. */
export function TranslateDialog({
	isOpen,
	onOpenChange,
	preset,
	own,
	onTranslate,
}: {
	isOpen: boolean;
	onOpenChange: (isOpen: boolean) => void;
	preset: string | undefined;
	own: string | null;
	onTranslate: (target: Target) => void;
}) {
	const language = document.documentElement.lang;
	// Without "Same as interface", which names no language to translate to.
	const options = outputLanguageOptions(language, language, null).slice(1);
	const [start] = useState(() =>
		firstChoice(pickedLanguage(), preset ?? null, own),
	);
	const [choice, setChoice] = useState<string | null>(() => {
		if (start === null) return null;
		return options.some((option) => option.id === start) ? start : "other";
	});
	const [code, setCode] = useState(() =>
		choice === "other" ? (start ?? "") : "",
	);
	const picked =
		choice === null
			? null
			: languageOf(choice === "other" ? code : choice, language);
	const ownPicked = picked !== null && isOwn(picked.tag, own);
	return (
		<Dialog
			title={t("translation.dialog")}
			isOpen={isOpen}
			onOpenChange={onOpenChange}
		>
			{(close) => (
				<form
					className={styles.form}
					onSubmit={(event) => {
						event.preventDefault();
						if (!picked || ownPicked) return;
						rememberLanguage(picked.tag);
						onTranslate({
							language: { tag: picked.tag, name: picked.name },
							tag: picked.tag,
						});
						close();
					}}
				>
					<Select
						label={t("translation.language")}
						options={options}
						value={choice}
						placeholder={t("translation.choose")}
						onChange={setChoice}
						description={
							ownPicked && choice !== "other"
								? t("translation.own", {
										language: languageName(picked.tag, language),
									})
								: undefined
						}
					/>
					{choice === "other" && (
						<TextField
							label={t("models.languageCode")}
							description={
								ownPicked
									? t("translation.own", {
											language: languageName(picked.tag, language),
										})
									: (picked?.label ?? t("models.languageCodeHelp"))
							}
							isDescriptionLive
							value={code}
							onChange={setCode}
							autoComplete="off"
							spellCheck="false"
							isInvalid={code.trim() !== "" && picked === null}
							errorMessage={t("models.unknownCode")}
						/>
					)}
					<DialogActions>
						<Button onPress={close}>{t("dialog.cancel")}</Button>
						<Button
							type="submit"
							variant="primary"
							isDisabled={!picked || ownPicked}
						>
							{t("translation.translate")}
						</Button>
					</DialogActions>
				</form>
			)}
		</Dialog>
	);
}
