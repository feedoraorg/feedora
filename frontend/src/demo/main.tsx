// SPDX-License-Identifier: AGPL-3.0-only

// The demo build's entry (`npm run build:demo`, vite.config.ts), in place of
// main.tsx: the recorded answers first, then the app as it is, then the
// banner once the interface language has loaded.
import "./install";
import "../main";
import { loadLanguage } from "../lib/language";
import { showBanner } from "./banner";

void loadLanguage().then(showBanner);
