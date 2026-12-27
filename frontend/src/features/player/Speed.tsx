// SPDX-License-Identifier: AGPL-3.0-only

import { useLocale } from "react-aria-components";
import { t } from "../../lib/i18n";
import { DialogTrigger } from "../../ui/Dialog";
import { IconButton } from "../../ui/IconButton";
import { PlusIcon, Svg } from "../../ui/icons/icons";
import { Popover } from "../../ui/Popover";
import { Slider } from "../../ui/Slider";
import styles from "./PlayerBar.module.css";
import { MAX_SPEED, MIN_SPEED, SPEED_STEP, toSpeed } from "./position";

/** "1.5×", in the interface's locale. */
function speedLabel(locale: string) {
	const format = new Intl.NumberFormat(locale, { maximumFractionDigits: 2 });
	return (value: number) => `${format.format(value)}×`;
}

/** The speed, from 0.5 to 2× by 0.1×, in a popover: slower and faster
    buttons around it, and a slider. The buttons stay enabled at the ends,
    doing nothing there, so that focus stays on them. */
export function Speed({
	rate,
	onChange,
}: {
	rate: number;
	onChange: (rate: number) => void;
}) {
	const { locale } = useLocale();
	const speed = speedLabel(locale);
	const by = (steps: number) => onChange(toSpeed(rate + steps * SPEED_STEP));
	return (
		<DialogTrigger>
			<IconButton
				label={t("player.speed", { speed: speed(rate) })}
				icon={<span className={styles.speed}>{speed(rate)}</span>}
			/>
			<Popover label={t("player.speedLabel")} placement="top end">
				<div className={styles.speedRow}>
					<IconButton
						label={t("player.slower")}
						icon={<MinusIcon />}
						onPress={() => by(-1)}
					/>
					<output className={styles.speedValue} aria-live="polite">
						{speed(rate)}
					</output>
					<IconButton
						label={t("player.faster")}
						icon={<PlusIcon />}
						onPress={() => by(1)}
					/>
				</div>
				<div className={styles.speedSlider}>
					<Slider
						label={t("player.speedLabel")}
						value={rate}
						min={MIN_SPEED}
						max={MAX_SPEED}
						step={SPEED_STEP}
						valueText={speed(rate)}
						onChange={(value) => onChange(toSpeed(value))}
					/>
				</div>
			</Popover>
		</DialogTrigger>
	);
}

/** Slower: Lucide's minus, here so that only the player's chunk holds it. */
function MinusIcon() {
	return (
		<Svg>
			<path d="M5 12h14" />
		</Svg>
	);
}
