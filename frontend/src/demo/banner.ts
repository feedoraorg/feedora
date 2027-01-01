// SPDX-License-Identifier: AGPL-3.0-only

import { t } from "../lib/i18n";
import styles from "./banner.module.css";

/** The install guide on the website. */
const INSTALL = "https://feedora.org/docs/install/";

/** The line above the app that says this is a read-only demo with invented
    content and some features off (architecture §4, Demo), in the interface
    language. */
export function showBanner() {
	const banner = document.createElement("aside");
	banner.className = styles.banner ?? "";
	const text = document.createElement("p");
	const link = document.createElement("a");
	link.href = INSTALL;
	link.textContent = t("demo.install");
	// Left unfilled, {install} says where the link goes in the sentence.
	const version = import.meta.env.FEEDORA_VERSION;
	const [before = "", after = ""] = t("demo.banner", { version }).split(
		"{install}",
	);
	text.append(before, link, after);
	banner.append(text);
	document.body.prepend(banner);
	if (styles.withBanner) document.body.classList.add(styles.withBanner);
}
