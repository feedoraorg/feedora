import { useLocale } from "react-aria-components";
import type { ArticleTranslation, Item } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { formatDay } from "../../lib/time";
import { Button, PlainButton } from "../../ui/Button";
import { SetupLinks } from "../summary/SummaryCard";
import { languageName, sizeLabel } from "../summary/summary";
import styles from "./Translation.module.css";
import type { Target, useTranslate } from "./useTranslate";

type Translate = ReturnType<typeof useTranslate>;

/** Above the title: what is translated, and the way back to the original
    (product §6, Translation); a long translation's question; a failure.
    What a model wrote or writes takes the AI panel's look, with the model
    and the day once written. Each press replaces the line's buttons, so
    `onAction` moves focus on. */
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
	const action = (label: string, onPress: () => void) => (
		<PlainButton className={styles.action} onPress={then(onPress)}>
			{label}
		</PlainButton>
	);
	if (asking && !run) {
		return (
			<div className={styles.asking}>
				<p className={styles.line}>
					{t("translation.big", { size: sizeLabel(asking, locale) })}
				</p>
				<div className={styles.choices}>
					<Button variant="primary" onPress={then(translate.confirm)}>
						{t("translation.translate")}
					</Button>
					<Button onPress={then(translate.cancel)}>
						{t("summary.notNow")}
					</Button>
				</div>
			</div>
		);
	}
	const { device } = translate;
	const stop = device && (
		<>
			{" · "}
			{action(t("translation.stop"), translate.stopDevice)}
		</>
	);
	if (device?.step === "downloading" && target) {
		return (
			<p role="status" className={styles.line}>
				{t("translation.downloading", {
					from: languageName(device.from, language),
					to: languageName(target.tag, language),
					percent: new Intl.NumberFormat(locale, { style: "percent" }).format(
						device.loaded,
					),
				})}
				{stop}
			</p>
		);
	}
	if (run?.status === "streaming" && target) {
		return (
			<p role="status" className={`${styles.line} ${styles.ai}`}>
				{t("translation.writing", {
					language: languageName(target.tag, language),
				})}
				{stop}
			</p>
		);
	}
	if (run?.status === "failed") {
		return (
			<p role="alert" className={`${styles.line} ${styles.ai}`}>
				{run.error.message}
				<SetupLinks code={run.error.code} />
				{target && !needsSetup(run.error.code) && (
					<>
						{" · "}
						{action(t("summary.retry"), () => translate.start(target))}
					</>
				)}
			</p>
		);
	}
	if (shown) {
		return (
			<p className={`${styles.line} ${styles.ai}`}>
				<strong className={styles.heading}>
					{item.lang
						? t("translation.from", {
								language: languageName(item.lang, language),
							})
						: t("translation.to", {
								language: languageName(shown.lang, language),
							})}
				</strong>{" "}
				<span dir="auto">{shown.model}</span>
				{" · "}
				{formatDay(shown.created_at, timeZone, locale)}
				{" · "}
				{action(t("reader.showOriginal"), () => translate.choose(null))}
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
						{" · "}
						{action(t("translation.again"), () =>
							translate.start(targetOf(shown.lang)),
						)}
					</>
				)}
			</p>
		);
	}
	if (item.translations.length > 0) {
		return (
			<p className={styles.line}>
				{action(t("reader.showTranslation"), () => translate.choose(undefined))}
			</p>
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
