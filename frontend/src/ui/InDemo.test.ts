// SPDX-License-Identifier: AGPL-3.0-only

import { createElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, expect, test, vi } from "vitest";
import { AddSourceButton } from "../features/sources/AddSourceButton";
import {
	NewTopicButton,
	SuggestTopicsButton,
} from "../features/topics/TopicButtons";
import { Button, DownloadButton } from "./Button";
import { DisabledInDemo, WorksInDemo } from "./InDemo";

const demo = vi.hoisted(() => ({ IS_DEMO: true }));
vi.mock("../lib/demo", () => demo);

beforeEach(() => {
	demo.IS_DEMO = true;
});

const button = (label: string) => createElement(Button, null, label);
const disabled = (node: ReactNode) =>
	/ (disabled|aria-disabled)=/.test(renderToStaticMarkup(node));

const Download = () =>
	DownloadButton({ href: "/api/opml", children: "Export" });

test("the demo greys out the controls inside, and says why", () => {
	const node = DisabledInDemo({ note: "Why", children: button("Fetch now") });
	expect(disabled(node)).toBe(true);
	expect(renderToStaticMarkup(node)).toContain("Why</p>");
	expect(disabled(DisabledInDemo({ children: createElement(Download) }))).toBe(
		true,
	);
});

test("a control that works in the demo keeps its own state", () => {
	const works = WorksInDemo({ children: button("Sign out") });
	expect(disabled(DisabledInDemo({ children: works }))).toBe(false);
});

test("Feedora itself greys nothing out and says nothing", () => {
	demo.IS_DEMO = false;
	const node = DisabledInDemo({ note: "Why", children: button("Fetch now") });
	expect(disabled(node)).toBe(false);
	expect(renderToStaticMarkup(node)).not.toContain("Why");
});

test("the buttons that add sources and topics are greyed out in the demo only", () => {
	const greyed = () => [
		disabled(createElement(AddSourceButton, { onAdded: () => {} })),
		disabled(createElement(NewTopicButton)),
		disabled(createElement(SuggestTopicsButton, { count: 2 })),
	];
	expect(greyed()).toEqual([true, true, true]);
	demo.IS_DEMO = false;
	expect(greyed()).toEqual([false, false, false]);
});
