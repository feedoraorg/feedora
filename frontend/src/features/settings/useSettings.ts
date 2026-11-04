import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { keepAppearance } from "../../app/boot";
import { api } from "../../lib/api";

export const SETTINGS_KEY = ["settings"] as const;

/** The signed-in user's settings with the instance's, every key filled. */
export function useSettings() {
	return useQuery({
		queryKey: SETTINGS_KEY,
		queryFn: ({ signal }) => api("get", "/api/settings", { signal }),
	});
}

/** Applies the theme and reader size as soon as they load or change, and
    keeps them on this device for the next start. */
export function useAppearance() {
	const settings = useSettings().data;
	const theme = settings?.theme;
	const readerSize = settings?.reader_size;
	useEffect(() => {
		if (theme && readerSize) keepAppearance({ theme, reader_size: readerSize });
	}, [theme, readerSize]);
}
