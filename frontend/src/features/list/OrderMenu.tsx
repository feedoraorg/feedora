// SPDX-License-Identifier: AGPL-3.0-only

import type { ReactNode } from "react";
import { t } from "../../lib/i18n";
import { IconButton } from "../../ui/IconButton";
import { CheckMenuItem, Menu, MenuTrigger } from "../../ui/Menu";

export type Order<K extends string> = {
	id: K;
	label: string;
	icon: ReactNode;
};

/** The order of a list or of a search's results: a button with the chosen
    one's icon, and its menu. */
export function OrderMenu<K extends string>({
	orders,
	value,
	onChange,
}: {
	orders: readonly [Order<K>, ...Order<K>[]];
	value: K;
	onChange: (order: K) => void;
}) {
	const chosen = orders.find(({ id }) => id === value) ?? orders[0];
	return (
		<MenuTrigger>
			<IconButton
				label={t("list.order", { order: chosen.label })}
				icon={chosen.icon}
			/>
			<Menu
				items={orders}
				selectionMode="single"
				disallowEmptySelection
				selectedKeys={[chosen.id]}
				// The ids are the orders'.
				onAction={(id) => onChange(id as K)}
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
