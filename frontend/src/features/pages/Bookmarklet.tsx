import { t } from "../../lib/i18n";
import { BookmarkletButton, Button } from "../../ui/Button";
import { showToast } from "../../ui/toasts";
import { Row } from "../settings/Rows";
import { bookmarklet } from "./saved";

/** Settings' Save to Feedora rows: the bookmarklet to drag, and its code to
    copy where nothing can be dragged, as on a phone. */
export function BookmarkletRows() {
	const code = bookmarklet(location.origin);
	const copy = async () => {
		try {
			// The clipboard needs https (or localhost).
			if (!navigator.clipboard) throw new Error("no clipboard");
			await navigator.clipboard.writeText(code);
			showToast(t("bookmarklet.copied"));
		} catch {
			showToast(t("reader.copyFailed"));
		}
	};
	return (
		<>
			<Row label={t("bookmarklet.drag")} help={t("bookmarklet.dragHelp")}>
				{() => (
					<BookmarkletButton
						code={code}
						onPress={() => showToast(t("bookmarklet.dragInstead"))}
					>
						{t("bookmarklet.name")}
					</BookmarkletButton>
				)}
			</Row>
			<Row label={t("bookmarklet.copy")} help={t("bookmarklet.copyHelp")}>
				{() => <Button onPress={copy}>{t("bookmarklet.copyButton")}</Button>}
			</Row>
		</>
	);
}
