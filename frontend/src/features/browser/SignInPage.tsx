// SPDX-License-Identifier: AGPL-3.0-only

import RFB from "@novnc/novnc";
import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { goBack } from "../../app/router";
import { ApiError } from "../../lib/api";
import type { SigningIn } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { useMediaQuery } from "../../lib/media";
import { Button } from "../../ui/Button";
import { Switch } from "../../ui/Switch";
import { TextField } from "../../ui/TextField";
import { showToast } from "../../ui/toasts";
import { toSignIn } from "../auth/signIn";
import type { PageHeader } from "../settings/SettingsPage";
import styles from "./SignInPage.module.css";
import {
	copiedText,
	endSignIn,
	openSignIn,
	signInFailure,
	siteOf,
	startSignIn,
	timeLeft,
	typeText,
	viewUrl,
} from "./signIn";

type State =
	| { kind: "opening" }
	| { kind: "open"; signIn: SigningIn }
	| { kind: "ended" }
	| { kind: "failed"; message: string };

const TO_SETTINGS = { view: "settings", section: "browser" } as const;

/** `/sign-in?url=`: the signed-in browser's window on a site, for the person
    to sign in there, until Done or its 15 minutes. Without `url`, or when a
    sign-in is open already, it shows the open one. */
export function SignInPage({
	url,
	header,
}: {
	url: string | null;
	header: PageHeader;
}) {
	const [state, setState] = useState<State>({ kind: "opening" });
	const started = useRef(false);

	useEffect(() => {
		// Once per page, even when React runs the effect twice.
		if (started.current) return;
		started.current = true;
		open(url).then(setState);
	}, [url]);

	/** Ends the sign-in; false, with the error shown, if it couldn't. */
	const done = async (): Promise<boolean> => {
		try {
			await endSignIn();
		} catch (failure) {
			toSignIn(failure);
			showToast(
				failure instanceof ApiError ? failure.message : t("error.unknown"),
			);
			return false;
		}
		showToast(t("signIn.ended"));
		goBack(TO_SETTINGS);
		return true;
	};

	return (
		<>
			{header()}
			<div className={styles.page}>
				{state.kind === "opening" && (
					<p className={styles.help} role="status">
						{url
							? t("signIn.opening", { site: siteOf(url) })
							: t("signIn.looking")}
					</p>
				)}
				{state.kind === "failed" && (
					<>
						<p role="alert" className={styles.error}>
							{state.message}
						</p>
						<div className={styles.actions}>
							<Button onPress={() => goBack(TO_SETTINGS)}>
								{t("signIn.back")}
							</Button>
						</div>
					</>
				)}
				{state.kind === "ended" && (
					<>
						<p role="status" className={styles.help}>
							{t("signIn.endedByItself")}
						</p>
						<div className={styles.actions}>
							<Button onPress={() => goBack(TO_SETTINGS)}>
								{t("signIn.back")}
							</Button>
						</div>
					</>
				)}
				{state.kind === "open" && (
					<OpenSignIn
						signIn={state.signIn}
						onDone={done}
						onEnded={() => setState({ kind: "ended" })}
					/>
				)}
			</div>
		</>
	);
}

/** Opens the sign-in, or finds the one open. */
async function open(url: string | null): Promise<State> {
	try {
		const current = await openSignIn();
		if (current) return { kind: "open", signIn: current };
		if (url === null) return { kind: "ended" };
		return { kind: "open", signIn: await startSignIn(url) };
	} catch (failure) {
		toSignIn(failure);
		// Opened meanwhile, as from another tab: that one shows.
		if (failure instanceof ApiError && failure.code === "browser_busy") {
			const current = await openSignIn().catch(() => null);
			if (current) return { kind: "open", signIn: current };
		}
		return { kind: "failed", message: signInFailure(failure) };
	}
}

function OpenSignIn({
	signIn,
	onDone,
	onEnded,
}: {
	signIn: SigningIn;
	onDone: () => Promise<boolean>;
	onEnded: () => void;
}) {
	const [now, setNow] = useState(Date.now);
	// While Done ends it, the view closing is no news.
	const ending = useRef(false);
	// Holds Done, the only button of the bar, which F6 focuses.
	const bar = useRef<HTMLDivElement>(null);
	const [isEnding, setEnding] = useState(false);
	// Remounts the view after it was cut off.
	const [attempt, setAttempt] = useState(0);
	const [isCut, setCut] = useState(false);
	// At its own size where Fit would draw a field a few pixels tall.
	const [size, setSize] = useState<WindowSize>(() =>
		matchMedia(NARROW).matches ? "actual" : "fit",
	);
	const scrolls = useMediaQuery(POINTER);
	const left = timeLeft(signIn.expires_at, now);

	useEffect(() => {
		const timer = setInterval(() => setNow(Date.now()), 1000);
		return () => clearInterval(timer);
	}, []);

	// The server ends it at its limit, which closes the view: the device's
	// clock may be off, so 0:00 here only waits for that.
	const closed = async () => {
		if (ending.current) return;
		// Ended by its time limit or elsewhere, or only the view cut off.
		const current = await openSignIn().catch(() => signIn);
		if (ending.current) return;
		if (current === null) onEnded();
		else setCut(true);
	};

	return (
		<>
			<div ref={bar} className={styles.bar}>
				<p className={styles.site} dir="ltr">
					{siteOf(signIn.url)}
				</p>
				<p className={styles.left} aria-live="off">
					{t("signIn.timeLeft", { time: left })}
				</p>
				<Button
					variant="primary"
					isPending={isEnding}
					onPress={async () => {
						ending.current = true;
						setEnding(true);
						if (await onDone()) return;
						ending.current = false;
						setEnding(false);
					}}
				>
					{t("signIn.done")}
				</Button>
			</div>
			<p className={styles.help}>{t("signIn.help")}</p>
			<Switch
				isSelected={size === "actual"}
				onChange={(isActual) => setSize(isActual ? "actual" : "fit")}
			>
				{t("signIn.actualSize")}
			</Switch>
			{size === "actual" && (
				<p className={styles.help}>
					{t(scrolls ? "signIn.scrollHelp" : "signIn.sizeHelp")}
				</p>
			)}
			{isCut ? (
				<div className={styles.cut}>
					<p role="alert">{t("signIn.cut")}</p>
					<Button
						onPress={() => {
							setCut(false);
							setAttempt((n) => n + 1);
						}}
					>
						{t("signIn.reconnect")}
					</Button>
				</div>
			) : (
				<Screen
					key={attempt}
					size={size}
					scrolls={scrolls}
					onClosed={closed}
					onLeave={() => bar.current?.querySelector("button")?.focus()}
				/>
			)}
			<Clipboard />
		</>
	);
}

type WindowSize = "fit" | "actual";

/** Where Actual size is the default: Fit draws the 1280-pixel window at a
    third of its size or less. */
const NARROW = "(width < 40rem)";

/** A mouse or a trackpad: Actual size then scrolls with scrollbars, and a
    drag selects in the window. A touch screen drags the view instead, as
    its touches all go to the window. */
const POINTER = "(pointer: fine)";

/** The browser's window, drawn by noVNC's client from the view relay: whole
    (Fit), or at its own size in a view that a drag moves (Actual size), with
    noVNC's own options. */
function Screen({
	size,
	scrolls,
	onClosed,
	onLeave,
}: {
	size: WindowSize;
	/** Actual size scrolls with scrollbars, rather than a drag. */
	scrolls: boolean;
	onClosed: () => void;
	/** F6: the window takes every other key, Tab included. */
	onLeave: () => void;
}) {
	const target = useRef<HTMLDivElement>(null);
	const rfb = useRef<RFB | null>(null);
	const leaveHint = useId();
	const closedRef = useRef(onClosed);
	closedRef.current = onClosed;

	useEffect(() => {
		if (!target.current) return;
		const client = new RFB(target.current, viewUrl(location), {
			shared: true,
		});
		client.background = "transparent";
		rfb.current = client;
		let isLeaving = false;
		client.addEventListener("disconnect", () => {
			if (!isLeaving) closedRef.current();
		});
		return () => {
			isLeaving = true;
			rfb.current = null;
			client.disconnect();
		};
	}, []);

	useEffect(() => {
		const client = rfb.current;
		if (!client) return;
		const isActual = size === "actual";
		client.scaleViewport = !isActual;
		// With a mouse, noVNC's own box scrolls, with scrollbars; by touch, a
		// drag moves the view, a tap still clicks.
		client.clipViewport = isActual && !scrolls;
		client.dragViewport = isActual && !scrolls;
	}, [size, scrolls]);

	return (
		<>
			<div
				ref={target}
				className={`${styles.screen} ${size === "actual" ? styles.actual : ""}`}
				role="application"
				aria-label={t("signIn.screen")}
				aria-describedby={leaveHint}
				onKeyDownCapture={(event) => {
					if (event.key !== "F6") return;
					// Before noVNC's own listener on its canvas, which sends it on.
					event.preventDefault();
					event.stopPropagation();
					onLeave();
				}}
			/>
			<p id={leaveHint} className={styles.help}>
				{t("signIn.leave")}
			</p>
		</>
	);
}

/** Below the window, one row: what is typed or pasted goes where the
    window's focus is (Send), and Copy from window puts what is selected
    there in the device's clipboard in one press (a phone's keyboard doesn't
    reach the window, and the window's Ctrl+V pastes the browser's own
    clipboard, not the device's). Where the device's clipboard can't be
    written (plain http), the text shows to copy by hand. */
function Clipboard() {
	const [text, setText] = useState("");
	const [isSending, setSending] = useState(false);
	const [isCopying, setCopying] = useState(false);
	const [byHand, setByHand] = useState<string | null>(null);
	// Selected as it shows, to copy at once.
	const byHandBox = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
	useEffect(() => {
		if (byHand !== null) byHandBox.current?.select();
	}, [byHand]);
	const failed = (failure: unknown) => {
		toSignIn(failure);
		showToast(
			failure instanceof ApiError ? failure.message : t("error.unknown"),
		);
	};
	const send = async (event?: FormEvent) => {
		event?.preventDefault();
		if (text === "" || isSending) return;
		setSending(true);
		try {
			await typeText(text);
			setText("");
		} catch (failure) {
			failed(failure);
		} finally {
			setSending(false);
		}
	};
	const copy = async () => {
		setCopying(true);
		setByHand(null);
		const copied = copiedText();
		try {
			const isWritten = await toDeviceClipboard(copied);
			const text = await copied;
			if (text === "") showToast(t("signIn.nothingCopied"));
			else if (isWritten) showToast(t("signIn.copiedHere"));
			else setByHand(text);
		} catch (failure) {
			failed(failure);
		} finally {
			setCopying(false);
		}
	};
	return (
		<div className={styles.clipboard}>
			<form className={styles.type} onSubmit={send}>
				<TextField
					label={t("signIn.type")}
					value={text}
					onChange={setText}
					autoComplete="off"
					autoCorrect="off"
					spellCheck="false"
				/>
				<Button type="submit" isDisabled={text === ""} isPending={isSending}>
					{t("signIn.send")}
				</Button>
				<Button onPress={copy} isPending={isCopying}>
					{t("signIn.copyFromWindow")}
				</Button>
			</form>
			<p className={styles.help}>{t("signIn.clipboardHelp")}</p>
			{byHand !== null && (
				<TextField
					label={t("signIn.copied")}
					value={byHand}
					isReadOnly
					isMultiline
					boxRef={byHandBox}
				/>
			)}
		</div>
	);
}

/** Writes `text`, once it comes, to the device's clipboard. A ClipboardItem
    holds the promise itself, so Safari keeps the press's permission while
    the window's text is asked for. Resolves to whether it was written:
    never without https (or localhost), nor an empty text. */
async function toDeviceClipboard(text: Promise<string>): Promise<boolean> {
	const blob = text.then((value) => {
		if (value === "") throw new Error("nothing copied");
		return new Blob([value], { type: "text/plain" });
	});
	// Its failure is the request's own, or nothing copied: told by the caller.
	blob.catch(() => {});
	try {
		if (!navigator.clipboard) return false;
		if (typeof ClipboardItem === "function" && navigator.clipboard.write) {
			await navigator.clipboard.write([
				new ClipboardItem({ "text/plain": blob }),
			]);
		} else {
			const value = await text;
			// Nothing copied leaves the device's clipboard as it was.
			if (value === "") return false;
			await navigator.clipboard.writeText(value);
		}
		return true;
	} catch {
		return false;
	}
}
