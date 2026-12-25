import { lazy } from "react";

// Its own chunk, loaded when the chat first opens, and before that once the
// browser is idle (architecture §14).
export const loadChat = () => import("../chat/ChatDrawer");
export const ChatDrawer = lazy(() =>
	loadChat().then((module) => ({ default: module.ChatDrawer })),
);

// Its own chunk, loaded with the first article's text and before that once
// the browser is idle: the initial bundle has no room for it.
export const loadHighlights = () => import("../highlights/HighlightLayer");
export const HighlightLayer = lazy(() =>
	loadHighlights().then((module) => ({ default: module.HighlightLayer })),
);

// Its own chunk, loaded when Translate to… is first chosen: its select is
// in no other chunk the reader loads.
export const TranslateDialog = lazy(() =>
	import("../translation/TranslateDialog").then((module) => ({
		default: module.TranslateDialog,
	})),
);
