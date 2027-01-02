// SPDX-License-Identifier: AGPL-3.0-only

import type { Settings } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";

/** The sections of Settings, in menu order; `/settings#<id>` opens one. */
export const SECTIONS = [
	"sources",
	"ai",
	"audio",
	"appearance",
	"account",
	"data",
] as const;

export type Section = (typeof SECTIONS)[number];

/** The groups a hash can name too, each with its section, which then opens
    scrolled to the group (product §9). `reading` is Recommendations,
    `browser` the Signed-in browser, `hidden` Recently hidden. */
const ANCHORS = {
	providers: "ai",
	models: "ai",
	language: "appearance",
	browser: "account",
	filters: "sources",
	hidden: "sources",
	reading: "data",
	offline: "data",
	danger: "data",
} as const satisfies Record<string, Section>;

export type Anchor = keyof typeof ANCHORS;

export type Place = { section: Section; anchor: Anchor | null };

/** The section a URL's hash names, with the group when it names one, or null
    for none or an unknown one. */
export function placeOf(hash: string): Place | null {
	const section = SECTIONS.find((id) => id === hash);
	if (section) return { section, anchor: null };
	if (!Object.hasOwn(ANCHORS, hash)) return null;
	const anchor = hash as Anchor;
	return { section: ANCHORS[anchor], anchor };
}

export type FetchInterval = Settings["fetch_interval_minutes"];

/** The fetch intervals offered, in minutes: every one the API accepts. */
export const FETCH_INTERVALS = [
	15, 30, 60, 120, 360, 720,
] as const satisfies readonly FetchInterval[];

export type SummariesPerDay = Settings["automatic_summaries_per_day"];

/** The daily limits of automatic summaries offered, No limit (0) last: every
    one the API accepts. */
export const SUMMARIES_PER_DAY = [
	5, 10, 25, 50, 100, 0,
] as const satisfies readonly SummariesPerDay[];

export type KeepTextDays = Settings["keep_text_days"];

/** The periods old read articles keep their text, in days, Forever (0) first:
    every one the API accepts. */
export const KEEP_TEXT_DAYS = [
	0, 182, 365, 730,
] as const satisfies readonly KeepTextDays[];

/** Whether going from `from` to `to` days, 0 for Forever, removes what
    `from` keeps (text, or audio files), which asks first. */
export function isShorter(from: number, to: number): boolean {
	return to !== 0 && (from === 0 || to < from);
}

export type KeepAudioDays = Settings["audio_keep_days"];

/** The periods audio digests keep their MP3, in days, Forever (0) last:
    every one the API accepts. */
export const KEEP_AUDIO_DAYS = [
	7, 30, 91, 365, 0,
] as const satisfies readonly KeepAudioDays[];

/** "15 min" under an hour, else "2 h". */
export function intervalLabel(minutes: FetchInterval): string {
	return minutes < 60
		? t("settings.minutes", { count: minutes })
		: t("settings.hours", { count: minutes / 60 });
}

/** Whether the word Reset Feedora asks for was typed: unlike a password,
    nobody types it by habit. Its case and spaces around it don't matter. */
export function isResetConfirmed(typed: string): boolean {
	return typed.trim().toLowerCase() === "reset";
}
