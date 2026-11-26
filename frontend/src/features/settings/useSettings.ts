import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { keepAppearance } from "../../app/boot";
import { api } from "../../lib/api";
import type { Settings } from "../../lib/apiTypes";
import { applyLanguage, automaticToSave } from "../../lib/language";
import { setLocaleChoice } from "../../lib/locale";

export const SETTINGS_KEY = ["settings"] as const;

// Whether the platforms' players were on as the app loaded, from the first
// settings it read: the page's CSP allows their frames only then (§15), so
// a change made since waits for the next load.
let playersAtLoad: boolean | undefined;

/** Whether the platforms' players were on as the app loaded; false until
    the settings have loaded. */
export function playersOnAtLoad(): boolean {
	return playersAtLoad ?? false;
}

/** The signed-in user's settings with the instance's, every key filled. */
export function useSettings() {
	return useQuery({
		queryKey: SETTINGS_KEY,
		queryFn: async ({ signal }) => {
			const settings = await api("get", "/api/settings", { signal });
			playersAtLoad ??= settings.reader_embeds;
			return settings;
		},
	});
}

/** Applies the theme, reader size, regional and time format and interface
    language as soon as they load or change, and keeps them on this device
    for the next start; on Automatic, saves the language it chose here. */
export function useAppearance() {
	const settings = useSettings().data;
	const theme = settings?.theme;
	const readerSize = settings?.reader_size;
	const region = settings?.region;
	const hourCycle = settings?.hour_cycle;
	const language = settings?.interface_language;
	useEffect(() => {
		if (theme && readerSize) keepAppearance({ theme, reader_size: readerSize });
	}, [theme, readerSize]);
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
