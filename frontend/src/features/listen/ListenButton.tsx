import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { canListen, listenTo } from "./start";

/** Listen to the text marked `data-listen={listenKey}` (architecture §12);
    a line saying why not where the browser can't read aloud. */
export function ListenButton({
	listenKey,
	title,
	href,
	unavailableClassName,
}: {
	listenKey: string;
	title: string;
	href: string;
	unavailableClassName?: string;
}) {
	if (!canListen())
		return <p className={unavailableClassName}>{t("listen.unavailable")}</p>;
	return (
		<Button onPress={() => listenTo({ key: listenKey, title, href })}>
			{t("listen.start")}
		</Button>
	);
}
