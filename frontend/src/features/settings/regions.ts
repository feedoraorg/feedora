// SPDX-License-Identifier: AGPL-3.0-only

import type { Settings } from "../../lib/apiTypes";
import {
	formatLocale,
	LANGUAGES,
	type Language,
	type LocaleChoice,
	t,
} from "../../lib/i18n";
import type { Option } from "../../ui/Option";

// The ISO 3166-1 alpha-2 regions, two letters each, with Kosovo (XK), which
// Intl names and formats. Intl can't list regions itself.
const CODES =
	"ADAEAFAGAIALAMAOAQARASATAUAWAXAZBABBBDBEBFBGBHBIBJBLBMBNBOBQBRBSBTBVBWBYBZCACCCDCFCGCHCICKCLCMCNCOCRCUCVCWCXCYCZDEDJDKDMDODZECEEEGEHERESETFIFJFKFMFOFRGAGBGDGEGFGGGHGIGLGMGNGPGQGRGSGTGUGWGYHKHMHNHRHTHUIDIEILIMINIOIQIRISITJEJMJOJPKEKGKHKIKMKNKPKRKWKYKZLALBLCLILKLRLSLTLULVLYMAMCMDMEMFMGMHMKMLMMMNMOMPMQMRMSMTMUMVMWMXMYMZNANCNENFNGNINLNONPNRNUNZOMPAPEPFPGPHPKPLPMPNPRPSPTPWPYQARERORSRURWSASBSCSDSESGSHSISJSKSLSMSNSOSRSSSTSVSXSYSZTCTDTFTGTHTJTKTLTMTNTOTRTTTVTWTZUAUGUMUSUYUZVAVCVEVGVIVNVUWFWSXKYEYTZAZMZW";

export const REGIONS: readonly string[] = CODES.match(/../g) ?? [];

/** What Automatic chose on this browser: the region and the time format the
    formatting locale gets from it while `choice` leaves them to it. */
export function automatic(
	language: string,
	choice: LocaleChoice,
	browser: string,
): { region?: string; hourCycle?: string } {
	const region = new Intl.Locale(
		formatLocale(language, { region: "auto", hour_cycle: "auto" }, browser),
	).region;
	const hourCycle = new Intl.Locale(
		formatLocale(language, { ...choice, hour_cycle: "auto" }, browser),
	).hourCycle;
	return { region, hourCycle };
}

/** The regional formats offered: Automatic, naming what it chose, then every
    region by its name in the interface language, with the `current` one
    even if it isn't listed (the API takes any two letters). */
export function regionOptions(
	language: string,
	autoRegion: string | undefined,
	current: string,
): Option<string>[] {
	const names = new Intl.DisplayNames(language, { type: "region" });
	const codes =
		current === "auto" || REGIONS.includes(current)
			? REGIONS
			: [...REGIONS, current];
	const regions = codes.map((id) => ({ id, label: names.of(id) ?? id }));
	regions.sort((a, b) => a.label.localeCompare(b.label, language));
	return [
		{
			id: "auto",
			label: autoRegion
				? t("settings.automaticChoice", {
						choice: names.of(autoRegion) ?? autoRegion,
					})
				: t("settings.automatic"),
		},
		...regions,
	];
}

type HourCycle = Settings["hour_cycle"];

/** The time formats offered: Automatic, naming what it chose, 12-hour and
    24-hour. */
export function hourCycleOptions(
	autoCycle: string | undefined,
): Option<HourCycle>[] {
	const name = (cycle: string | undefined) =>
		cycle === "h11" || cycle === "h12"
			? t("settings.hours12")
			: cycle
				? t("settings.hours24")
				: undefined;
	const chose = name(autoCycle);
	return [
		{
			id: "auto",
			label: chose
				? t("settings.automaticChoice", { choice: chose })
				: t("settings.automatic"),
		},
		{ id: "h12", label: t("settings.hours12") },
		{ id: "h23", label: t("settings.hours24") },
	];
}

// Names in itself that CLDR shortens: Indonesian calls its language
// "Indonesia", the country's name, where pickers say "Bahasa Indonesia".
const OWN_NAMES: Record<string, string> = { id: "Bahasa Indonesia" };

/** A language's name in itself, such as "Français", so that it can be found
    whatever the interface's language. */
function ownName(code: string): string {
	if (OWN_NAMES[code]) return OWN_NAMES[code];
	const name =
		new Intl.DisplayNames(code, { type: "language" }).of(code) ?? code;
	return name.charAt(0).toLocaleUpperCase(code) + name.slice(1);
}

/** The interface languages offered: Automatic, naming what it chose, then
    each language by its own name, whatever the interface's language: those
    in Latin letters first, alphabetically, then the other scripts'. */
export function languageOptions(
	autoLanguage: Language,
): Option<"auto" | Language>[] {
	return [
		{
			id: "auto",
			label: t("settings.automaticChoice", { choice: ownName(autoLanguage) }),
		},
		...LANGUAGES.map((code) => ({ id: code, label: ownName(code) })).sort(
			(a, b) => a.label.localeCompare(b.label, "en"),
		),
	];
}

/** The time zones this browser knows, by their IANA name with spaces, and
    `current` if it doesn't know it. */
export function timeZoneOptions(current: string): Option<string>[] {
	const zones = new Set(Intl.supportedValuesOf("timeZone"));
	zones.add("UTC");
	zones.add(current);
	return [...zones]
		.sort()
		.map((id) => ({ id, label: id.replaceAll("_", " ") }));
}
