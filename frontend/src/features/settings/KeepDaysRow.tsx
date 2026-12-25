import { type ReactNode, useState } from "react";
import { Dialog } from "../../ui/Dialog";
import { Select } from "../../ui/Select";
import { Row } from "./Rows";
import { isShorter } from "./sections";

/** What the question about a shorter period needs. */
export type ShorterPeriod<Days> = {
	days: Days;
	onCancel: () => void;
	onConfirm: () => void;
};

/** How long something is kept. A shorter period deletes, so it asks first with
    `children`; a longer one, or Forever, saves at once. */
export function KeepDaysRow<Days extends number>({
	label,
	help,
	periods,
	nameOf,
	value,
	onChange,
	question,
	questionId,
	children,
}: {
	label: string;
	help: string;
	periods: readonly Days[];
	nameOf: (days: Days) => string;
	value: Days;
	onChange: (days: Days) => void;
	question: string;
	/** The element of `children` that describes the dialog, if any. */
	questionId?: string;
	children: (asked: ShorterPeriod<Days>) => ReactNode;
}) {
	const [asked, setAsked] = useState<Days | null>(null);
	return (
		<Row label={label} help={help}>
			{(labels) => (
				<>
					<Select
						{...labels}
						options={periods.map((days) => ({
							id: String(days),
							label: nameOf(days),
						}))}
						value={String(value)}
						onChange={(id) => {
							// Ids come from `periods`.
							const days = Number(id) as Days;
							if (isShorter(value, days)) setAsked(days);
							else onChange(days);
						}}
					/>
					<Dialog
						title={question}
						role="alertdialog"
						aria-describedby={questionId}
						isOpen={asked !== null}
						onOpenChange={(isOpen) => !isOpen && setAsked(null)}
					>
						{(close) =>
							asked !== null &&
							children({
								days: asked,
								onCancel: close,
								onConfirm: () => {
									onChange(asked);
									close();
								},
							})
						}
					</Dialog>
				</>
			)}
		</Row>
	);
}
