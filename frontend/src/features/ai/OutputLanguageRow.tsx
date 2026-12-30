// SPDX-License-Identifier: AGPL-3.0-only

import { useState } from "react";
import type { Settings } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { isComposingPress } from "../../lib/keys";
import { Select } from "../../ui/Select";
import { TextField } from "../../ui/TextField";
import { Row } from "../settings/Rows";
import rows from "../settings/Settings.module.css";
import {
	languageOf,
	OUTPUT_LANGUAGES,
	outputLanguageOptions,
} from "./outputLanguage";

type Value = Settings["ai_output_language"];

/** The select's choice for a stored value: a language not among the 20 is
    Other, with its code in the field. */
export function choiceOf(value: Value): string {
	if (value === "interface") return value;
	return (OUTPUT_LANGUAGES as readonly string[]).includes(value.tag)
		? value.tag
		: "other";
}

/** The code in the field for a stored value: a language outside the 20. */
function storedCode(value: Value): string {
	return value !== "interface" && choiceOf(value) === "other" ? value.tag : "";
}

/** The AI output language: Same as interface, one of the 20, or any code
    that names a language. */
export function OutputLanguageRow({
	value,
	interfaceSetting,
	automaticLanguage,
	onChange,
}: {
	value: Value;
	interfaceSetting: string;
	automaticLanguage: string | null;
	onChange: (value: Value) => void;
}) {
	const language = document.documentElement.lang;
	// The select and the field show the stored value, which a failed save
	// rolls back, except while Other was just picked and no code saved yet.
	const stored = value === "interface" ? value : value.tag;
	const [shown, setShown] = useState(stored);
	const [isOtherPicked, setOtherPicked] = useState(false);
	const [code, setCode] = useState(() => storedCode(value));
	if (shown !== stored) {
		setShown(stored);
		setOtherPicked(false);
		setCode(storedCode(value));
	}
	const choice = isOtherPicked ? "other" : choiceOf(value);
	const typed = code.trim() ? languageOf(code, language) : null;
	// A code is saved once it names a language, when the field is left.
	const commit = () => {
		if (!typed) return;
		if (value !== "interface" && value.tag === typed.tag) return;
		onChange({ tag: typed.tag, name: typed.name });
	};
	return (
		<Row
			label={t("models.outputLanguage")}
			help={t("models.outputLanguageHelp")}
		>
			{(labels) => (
				<div className={rows.form}>
					<Select
						{...labels}
						options={outputLanguageOptions(
							language,
							interfaceSetting,
							automaticLanguage,
						)}
						value={choice}
						onChange={(id) => {
							setOtherPicked(id === "other");
							if (id === "other") return;
							setCode(storedCode(value));
							if (id === "interface") return onChange("interface");
							const picked = languageOf(id, language);
							if (picked) onChange({ tag: picked.tag, name: picked.name });
						}}
					/>
					{choice === "other" && (
						<TextField
							label={t("models.languageCode")}
							description={typed?.label ?? t("models.languageCodeHelp")}
							// The name, as it is typed, is read out.
							isDescriptionLive
							value={code}
							onChange={setCode}
							onBlur={commit}
							onKeyDown={(event) => {
								if (
									event.key === "Enter" &&
									!isComposingPress(event.nativeEvent)
								) {
									commit();
								}
							}}
							autoComplete="off"
							spellCheck="false"
							isInvalid={code.trim() !== "" && typed === null}
							errorMessage={t("models.unknownCode")}
						/>
					)}
				</div>
			)}
		</Row>
	);
}
