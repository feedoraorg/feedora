import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useState } from "react";
import { useLocale } from "react-aria-components";
import { ApiError, api } from "../../lib/api";
import type { Provider } from "../../lib/apiTypes";
import { plural, t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { Dialog, DialogActions, DialogTrigger } from "../../ui/Dialog";
import { FormError, messageOf } from "../settings/AccountSection";
import { Group } from "../settings/Rows";
import settings from "../settings/Settings.module.css";
import styles from "./Providers.module.css";
import { inUseMessage, keyLabel } from "./providers";

const PROVIDERS_KEY = ["providers"] as const;
// The section's heading, from SettingsPage.
const HEADING = "providers-title";

/** The AI providers, each with Test connection and Delete. */
export function ProvidersSection() {
	const providers = useQuery({
		queryKey: PROVIDERS_KEY,
		queryFn: ({ signal }) => api("get", "/api/providers", { signal }),
	});
	// Once a deleted provider's card is gone, with its dialog and the button
	// the dialog would give the focus back to, the focus goes to the heading.
	const [deletes, setDeletes] = useState(0);
	const count = providers.data?.length;
	useEffect(() => {
		if (deletes === 0 || count === undefined) return;
		let frame = requestAnimationFrame(() => {
			frame = requestAnimationFrame(() => {
				if (document.activeElement === document.body) {
					document.getElementById(HEADING)?.focus();
				}
			});
		});
		return () => cancelAnimationFrame(frame);
	}, [deletes, count]);
	if (!providers.data) {
		return (
			providers.isError && (
				<div className={settings.failed}>
					<p>{providers.error.message}</p>
					<Button onPress={() => void providers.refetch()}>
						{t("list.retry")}
					</Button>
				</div>
			)
		);
	}
	return (
		<Group description={t("providers.description")} isCards>
			{providers.data.length === 0 ? (
				<p className={settings.help}>{t("providers.empty")}</p>
			) : (
				<ul className={styles.list}>
					{providers.data.map((provider) => (
						<ProviderCard
							key={provider.id}
							provider={provider}
							onDeleted={() => setDeletes((n) => n + 1)}
						/>
					))}
				</ul>
			)}
		</Group>
	);
}

function ProviderCard({
	provider,
	onDeleted,
}: {
	provider: Provider;
	onDeleted: () => void;
}) {
	const queryClient = useQueryClient();
	const { locale } = useLocale();
	const id = useId();
	const test = useMutation({
		mutationFn: () =>
			api("post", "/api/providers/{provider_id}/test", {
				path: { provider_id: provider.id },
			}),
		networkMode: "always",
	});
	const remove = useMutation({
		mutationFn: () =>
			api("delete", "/api/providers/{provider_id}", {
				path: { provider_id: provider.id },
			}),
		networkMode: "always",
		// Newly in use, or already gone: either way the list has changed.
		onError: () => queryClient.invalidateQueries({ queryKey: PROVIDERS_KEY }),
		onSuccess: async () => {
			await queryClient.invalidateQueries({ queryKey: PROVIDERS_KEY });
			onDeleted();
		},
	});
	const removeError =
		remove.error instanceof ApiError &&
		remove.error.code === "provider_in_use" &&
		provider.used_by.length > 0
			? inUseMessage(provider.used_by, locale)
			: remove.isError && messageOf(remove.error, locale);
	const tested = test.data
		? plural("providers.models", test.data.models, {
				count: new Intl.NumberFormat(locale).format(test.data.models),
			})
		: test.isError && messageOf(test.error, locale);

	return (
		<li className={`${settings.card} ${styles.provider}`}>
			<div className={settings.text}>
				<h3 id={id} className={settings.label}>
					{provider.name}
				</h3>
				<p className={`${settings.help} ${styles.url}`}>{provider.base_url}</p>
				<p className={provider.needs_key ? styles.problem : settings.help}>
					{keyLabel(provider)}
				</p>
				<p
					role="status"
					className={test.isError ? styles.problem : settings.help}
				>
					{test.isPending ? "" : tested || ""}
				</p>
			</div>
			<div className={styles.actions}>
				<Button
					isPending={test.isPending}
					onPress={() => test.mutate()}
					aria-describedby={id}
				>
					{t("providers.test")}
				</Button>
				<DialogTrigger onOpenChange={() => remove.reset()}>
					<Button aria-describedby={id}>{t("providers.delete")}</Button>
					<Dialog
						title={t("providers.deleteTitle", { name: provider.name })}
						role="alertdialog"
					>
						{(close) => (
							<>
								<p>{t("providers.deleteText")}</p>
								{removeError && <FormError>{removeError}</FormError>}
								<DialogActions>
									<Button onPress={close}>{t("dialog.cancel")}</Button>
									<Button
										variant="danger"
										isPending={remove.isPending}
										onPress={() => remove.mutate()}
									>
										{t("providers.delete")}
									</Button>
								</DialogActions>
							</>
						)}
					</Dialog>
				</DialogTrigger>
			</div>
		</li>
	);
}
