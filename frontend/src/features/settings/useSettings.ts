// SPDX-License-Identifier: AGPL-3.0-only

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useAppearanceOfOtherTabs } from "../../app/appearance";
import { followSettingsReset, reloadPage } from "../../app/deviceReset";
import { api } from "../../lib/api";
import type { Settings } from "../../lib/apiTypes";
import type { QueryChoice } from "../../lib/heldQuery";
import { applyLanguage, automaticToSave } from "../../lib/language";
import { setLocaleChoice } from "../../lib/locale";

export const SETTINGS_KEY = ["settings"] as const;

/** The signed-in user's settings with the instance's, every key filled. */
export function useSettings(choice: QueryChoice = {}) {
	return useQuery({
		...choice,
		queryKey: SETTINGS_KEY,
		queryFn: ({ signal }) => api("get", "/api/settings", { signal }),
	});
}

/** Applies the regional and time format and interface language as soon as
    they load or change, and keeps them on this device for the next start; on
    Automatic, saves the language it chose here. Applies the theme and reader
    size another tab of this device chose, and follows Reset all settings,
    made here or on another device. */
export function useAppearance() {
	useAppearanceOfOtherTabs();
	const settings = useSettings().data;
	const resetAt = settings?.devices_reset_at;
	useEffect(() => {
		if (resetAt !== undefined && followSettingsReset(resetAt)) reloadPage();
	}, [resetAt]);
	const region = settings?.region;
	const hourCycle = settings?.hour_cycle;
	const language = settings?.interface_language;
	useEffect(() => {
		if (region && hourCycle) setLocaleChoice({ region, hour_cycle: hourCycle });
	}, [region, hourCycle]);
	// A language change saved here applies once saved (SettingsSections),
	// not while the server hasn't stored it yet.
	const queryClient = useQueryClient();
	useEffect(() => {
		const changing = queryClient.isMutating({
			mutationKey: SETTINGS_KEY,
			predicate: (mutation) =>
				Object.hasOwn(Object(mutation.state.variables), "interface_language"),
		});
		if (language && !changing) applyLanguage(language);
	}, [language, queryClient]);
	// The AI follows the language Automatic chose on the device that started
	// last: the server can't resolve it. A failure leaves the last one saved.
	const automatic = settings?.automatic_language;
	useEffect(() => {
		if (!language || automatic === undefined) return;
		const shown = document.documentElement.lang;
		const chosen = automaticToSave(language, automatic, shown);
		if (!chosen) return;
		api("patch", "/api/settings", { body: { automatic_language: chosen } })
			.then(({ automatic_language }) =>
				// Only its own key: other changes may have come since.
				queryClient.setQueryData<Settings>(
					SETTINGS_KEY,
					(current) => current && { ...current, automatic_language },
				),
			)
			.catch(() => {});
	}, [language, automatic, queryClient]);
}
