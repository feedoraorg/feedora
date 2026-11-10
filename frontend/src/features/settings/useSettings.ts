import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { keepAppearance } from "../../app/boot";
import { api } from "../../lib/api";
import { applyLanguage } from "../../lib/language";
import { setLocaleChoice } from "../../lib/locale";

export const SETTINGS_KEY = ["settings"] as const;

/** The signed-in user's settings with the instance's, every key filled. */
export function useSettings() {
	return useQuery({
		queryKey: SETTINGS_KEY,
		queryFn: ({ signal }) => api("get", "/api/settings", { signal }),
	});
}

/** Applies the theme, reader size, regional and time format and interface
    language as soon as they load or change, and keeps them on this device
    for the next start. */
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
}
