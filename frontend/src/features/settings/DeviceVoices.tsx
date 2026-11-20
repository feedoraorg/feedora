import { useState } from "react";
import { useLocale } from "react-aria-components";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Select } from "../../ui/Select";
import { Slider } from "../../ui/Slider";
import { canListen } from "../listen/start";
import {
	byLanguage,
	chooseVoice,
	preview,
	RATE_MAX,
	RATE_MIN,
	readVoices,
	storeListenRate,
	useListenRate,
	useVoices,
} from "../listen/voices";
import { closePlayer, usePlaying } from "../player/player";
import { speedLabel } from "../player/SpeedMenu";
import { Group, Row } from "./Rows";
import styles from "./Settings.module.css";

// The Select's id for no choice: the browser's own voice.
const BROWSER = "browser";

/** Device voices (product §8): Listen's voice for each language of the
    browser's voices, with a free Preview, and its speed, on this device. */
export function DeviceVoices() {
	if (!canListen())
		return (
			<Group title={t("voices.title")} description={t("listen.unavailable")} />
		);
	return <Voices />;
}

function Voices() {
	const voices = useVoices();
	const [chosen, setChosen] = useState(readVoices);
	const rate = useListenRate();
	const playing = usePlaying();
	const { locale } = useLocale();
	const speed = speedLabel(locale);
	const names = languageNames(locale);
	const languages = [...byLanguage(voices)]
		.map(([language, list]) => ({ language, list, name: names(language) }))
		.sort((a, b) => a.name.localeCompare(b.name, locale));
	const say = (language: string, voice: SpeechSynthesisVoice | undefined) => {
		// Not over what Listen reads; a paused Listen keeps its place.
		if (playing?.kind === "listen" && speechSynthesis.speaking) closePlayer();
		preview(language, voice, rate);
	};
	return (
		<Group title={t("voices.title")} description={t("voices.help")}>
			<Row label={t("voices.speed")}>
				{() => (
					<span className={styles.speed}>
						<Slider
							label={t("voices.speed")}
							value={rate}
							min={RATE_MIN}
							max={RATE_MAX}
							step={0.1}
							valueText={speed(rate)}
							onChange={(value) => {
								// 0.1 steps, without the float's tail.
								storeListenRate(Math.round(value * 10) / 10);
							}}
						/>
						<span className={styles.value} aria-hidden>
							{speed(rate)}
						</span>
					</span>
				)}
			</Row>
			{languages.length === 0 && (
				<p className={styles.row}>{t("voices.none")}</p>
			)}
			{languages.map(({ language, list, name }) => {
				const uri = chosen[language];
				const voice = list.find((each) => each.voiceURI === uri);
				return (
					<Row key={language} label={name}>
						{(labels) => (
							<span className={styles.voice}>
								<Select
									{...labels}
									options={[
										{ id: BROWSER, label: t("voices.default") },
										...list.map((each) => ({
											id: each.voiceURI,
											label: each.name,
										})),
									]}
									value={voice?.voiceURI ?? BROWSER}
									onChange={(id) =>
										setChosen(chooseVoice(language, id === BROWSER ? null : id))
									}
								/>
								<Button
									aria-label={t("voices.previewOf", { language: name })}
									onPress={() => say(language, voice)}
								>
									{t("voices.preview")}
								</Button>
							</span>
						)}
					</Row>
				);
			})}
		</Group>
	);
}

/** A language's name in the interface's language, its first letter capital:
    French names languages in lower case. */
function languageNames(locale: string) {
	const names = new Intl.DisplayNames([locale], { type: "language" });
	return (language: string) => {
		let name = language;
		try {
			name = names.of(language) ?? language;
		} catch {}
		return name.charAt(0).toLocaleUpperCase(locale) + name.slice(1);
	};
}
