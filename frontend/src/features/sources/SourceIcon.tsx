// SPDX-License-Identifier: AGPL-3.0-only

import { useState } from "react";
import type { Source } from "../../lib/apiTypes";
import styles from "./SourceIcon.module.css";
import { SOURCE_KINDS } from "./sourceKinds";

export type SourceIconProps = {
	kind: Source["kind"];
	/** The site's icon, if it has one. */
	src: string | null;
};

/** The site's icon, else, or if it doesn't load, the default icon of the
    source's kind. */
export function SourceIcon({ kind, src }: SourceIconProps) {
	const [failed, setFailed] = useState<string | null>(null);
	if (!src || failed === src) {
		const Icon = SOURCE_KINDS[kind].icon;
		return <Icon />;
	}
	return (
		<img
			src={src}
			alt=""
			width={18}
			height={18}
			referrerPolicy="no-referrer"
			className={styles.icon}
			onError={() => setFailed(src)}
		/>
	);
}
