import { useLocale } from "react-aria-components";
import type { ArticleTranslation, Item } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { formatDay } from "../../lib/time";
import { Button, PlainButton } from "../../ui/Button";
import { Notice } from "../../ui/Card";
import { LanguagesIcon } from "../../ui/icons/icons";
import { SetupLinks } from "../summary/SummaryCard";
import { languageName, sizeLabel } from "../summary/summary";
import styles from "./Translation.module.css";
import type { Target, useTranslate } from "./useTranslate";

type Translate = ReturnType<typeof useTranslate>;

/** The translation's notice (product §6, Translation; §5, App cards): what
    is translated, and the way back to the original; a long translation's
    question; a failure. What a model wrote or writes is an AI notice, with
    the model and the day once written. Each press replaces the notice's
    buttons, so `onAction` moves focus on. */
export function TranslationLine({
	item,
	translate,
	shown,
	highlights = 0,
	timeZone,
	onAction,
}: {
	item: Item;
	translate: Translate;
	shown: ArticleTranslation | null;
	/** The original's highlights, which a translation doesn't show. */
	highlights?: number;
	timeZone: string;
	onAction: () => void;
}) {
	const { locale } = useLocale();
	const language = document.documentElement.lang;
	const { run, asking, target } = translate;
	const then = (onPress: () => void) => () => {
		onPress();
		onAction();
	};
	const button = (label: string, onPress: () => void) => (
		<Button onPress={then(onPress)}>{label}</Button>
	);
	const icon = <LanguagesIcon />;
	if (asking && !run) {
		return (
			<Notice
				icon={icon}
				action={
					<>
						{button(t("translation.translate"), translate.confirm)}
						{button(t("summary.notNow"), translate.cancel)}
					</>
				}
			>
				{t("translation.big", { size: sizeLabel(asking, locale) })}
			</Notice>
		);
	}
	const { device } = translate;
	const stop = device && button(t("translation.stop"), translate.stopDevice);
	if (device?.step === "downloading" && target) {
		return (
			<Notice role="status" icon={icon} action={stop}>
				{t("translation.downloading", {
					from: languageName(device.from, language),
					to: languageName(target.tag, language),
					percent: new Intl.NumberFormat(locale, { style: "percent" }).format(
						device.loaded,
					),
				})}
			</Notice>
		);
	}
	if (run?.status === "streaming" && target) {
		return (
			<Notice ai role="status" icon={icon} action={stop}>
				{t("translation.writing", {
					language: languageName(target.tag, language),
				})}
			</Notice>
		);
	}
	if (run?.status === "failed") {
		return (
			<Notice
				ai
				role="alert"
				icon={icon}
				action={
					target &&
					!needsSetup(run.error.code) &&
					button(t("summary.retry"), () => translate.start(target))
				}
			>
				{run.error.message}
				<SetupLinks code={run.error.code} />
			</Notice>
		);
	}
	if (shown) {
		return (
			<Notice
				ai
				icon={icon}
				action={
					<>
						{shown.text_changed &&
							button(t("translation.again"), () =>
								translate.start(targetOf(shown.lang)),
							)}
						{button(t("reader.showOriginal"), () => translate.choose(null))}
					</>
				}
			>
				<strong className={styles.heading}>
					{item.lang
						? t("translation.from", {
								language: languageName(item.lang, language),
							})
						: t("translation.to", {
								language: languageName(shown.lang, language),
							})}
				</strong>{" "}
				<span className={styles.muted}>
					<span dir="auto">{shown.model}</span>
					{" · "}
					{formatDay(shown.created_at, timeZone, locale)}
					{highlights > 0 && (
						<>
							{" · "}
							{plural("highlights.onOriginal", highlights)}
						</>
					)}
					{shown.text_changed && (
						<>
							{" · "}
							{t("translation.changed")}
						</>
					)}
				</span>
			</Notice>
		);
	}
	if (item.translations.length > 0) {
		return (
			<Notice icon={icon}>
				<PlainButton
					className={styles.action}
					onPress={then(() => translate.choose(undefined))}
				>
					{t("reader.showTranslation")}
				</PlainButton>
			</Notice>
		);
	}
	return null;
}

/** A failure only a setting fixes: Retry would fail again. */
function needsSetup(code: string): boolean {
	return code === "ai_not_configured";
}

/** The target that translates into `tag` again, with the English name the
    server's prompt takes. */
export function targetOf(tag: string): Target {
	return { language: { tag, name: languageName(tag, "en") }, tag };
}
