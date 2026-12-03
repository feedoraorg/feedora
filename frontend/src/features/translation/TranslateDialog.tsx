import { useState } from "react";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions } from "../../ui/Dialog";
import { Select } from "../../ui/Select";
import { TextField } from "../../ui/TextField";
import { languageOf, outputLanguageOptions } from "../ai/outputLanguage";
import styles from "./Translation.module.css";
import { pickedLanguage, rememberLanguage } from "./translation";
import type { Target } from "./useTranslate";

/** Translate to…: the AI output language's list (its 20 languages and Other
    language…), the last one picked on this device, else `preset`, chosen. */
export function TranslateDialog({
	isOpen,
	onOpenChange,
	preset,
	onTranslate,
}: {
	isOpen: boolean;
	onOpenChange: (isOpen: boolean) => void;
	preset: string | undefined;
	onTranslate: (target: Target) => void;
}) {
	const language = document.documentElement.lang;
	// Without "Same as interface", which names no language to translate to.
	const options = outputLanguageOptions(language, language).slice(1);
	const [choice, setChoice] = useState(() => {
		const start = pickedLanguage() ?? preset ?? "en";
		return options.some((option) => option.id === start) ? start : "other";
	});
	const [code, setCode] = useState(() =>
		choice === "other" ? (pickedLanguage() ?? "") : "",
	);
	const picked = languageOf(choice === "other" ? code : choice, language);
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
						if (!picked) return;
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
						onChange={setChoice}
					/>
					{choice === "other" && (
						<TextField
							label={t("models.languageCode")}
							description={picked?.label ?? t("models.languageCodeHelp")}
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
						<Button type="submit" variant="primary" isDisabled={!picked}>
							{t("translation.translate")}
						</Button>
					</DialogActions>
				</form>
			)}
		</Dialog>
	);
}
