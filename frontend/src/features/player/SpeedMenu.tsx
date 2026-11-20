import { useLocale } from "react-aria-components";
import { t } from "../../lib/i18n";
import { IconButton } from "../../ui/IconButton";
import { CheckMenuItem, Menu, MenuTrigger } from "../../ui/Menu";
import styles from "./PlayerBar.module.css";
import { SPEEDS } from "./position";

/** "1.5×", in the interface's locale. */
export function speedLabel(locale: string) {
	const format = new Intl.NumberFormat(locale, { maximumFractionDigits: 2 });
	return (value: number) => `${format.format(value)}×`;
}

/** The speed, chosen from SPEEDS in a menu: one set in Settings › Audio,
    between them, checks none. */
export function SpeedMenu({
	rate,
	onChange,
}: {
	rate: number;
	onChange: (rate: number) => void;
}) {
	const { locale } = useLocale();
	const speed = speedLabel(locale);
	return (
		<MenuTrigger>
			<IconButton
				label={t("player.speed", { speed: speed(rate) })}
				icon={<span className={styles.speed}>{speed(rate)}</span>}
			/>
			<Menu
				items={SPEEDS.map((value) => ({ id: value, label: speed(value) }))}
				selectionMode="single"
				disallowEmptySelection
				selectedKeys={[rate]}
				onAction={(value) => onChange(Number(value))}
			>
				{(item) => (
					<CheckMenuItem id={item.id} textValue={item.label}>
						{item.label}
					</CheckMenuItem>
				)}
			</Menu>
		</MenuTrigger>
	);
}
