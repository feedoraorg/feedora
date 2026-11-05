import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale } from "react-aria-components";
import { api } from "../../lib/api";
import type { DatabaseSize } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { showToast } from "../../ui/toasts";
import { Group, Row } from "../settings/Rows";
import type { PageHeader } from "../settings/SettingsPage";
import { isNetworkError } from "../status/status";
import styles from "./System.module.css";
import { formatSize } from "./size";

const DATABASE_KEY = ["database"] as const;

/** The System page: the database, with Compact database. */
export function SystemPage({ header }: { header: PageHeader }) {
	return (
		<>
			{header()}
			<div className={styles.body}>
				<DatabaseGroup />
			</div>
		</>
	);
}

function DatabaseGroup() {
	const { locale } = useLocale();
	const queryClient = useQueryClient();
	const database = useQuery({
		queryKey: DATABASE_KEY,
		queryFn: ({ signal }) => api("get", "/api/database", { signal }),
	});
	const compact = useMutation({
		mutationFn: () => api("post", "/api/database/compact"),
		networkMode: "always",
		onSuccess: (size) => {
			queryClient.setQueryData<DatabaseSize>(DATABASE_KEY, size);
			showToast(t("system.compacted", { size: formatSize(size.size, locale) }));
		},
		onError: (error) => {
			// The connection banner tells of a lost connection.
			if (!isNetworkError(error)) showToast(t("system.compactFailed"));
		},
	});
	const size = database.data;
	return (
		<Group title={t("system.database")}>
			<Row
				label={t("system.size")}
				help={
					size
						? sizeHelp(size, locale)
						: database.isError
							? t("system.sizeFailed", { error: database.error.message })
							: undefined
				}
			>
				{() => (
					<Button
						isDisabled={!size}
						isPending={compact.isPending}
						onPress={() => compact.mutate()}
					>
						{t("system.compact")}
					</Button>
				)}
			</Row>
		</Group>
	);
}

function sizeHelp({ size, unused }: DatabaseSize, locale: string): string {
	const values = {
		size: formatSize(size, locale),
		unused: formatSize(unused, locale),
	};
	return unused > 0
		? t("system.sizeUnused", values)
		: t("system.sizeNoneUnused", values);
}
