import RFB from "@novnc/novnc";
import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { goBack } from "../../app/router";
import { ApiError } from "../../lib/api";
import type { SigningIn } from "../../lib/apiTypes";
import { t } from "../../lib/i18n";
import { Button } from "../../ui/Button";
import { TextField } from "../../ui/TextField";
import { showToast } from "../../ui/toasts";
import { toSignIn } from "../auth/signIn";
import { copyText } from "../reader/clipboard";
import type { PageHeader } from "../settings/SettingsPage";
import styles from "./SignInPage.module.css";
import {
	endSignIn,
	keysymsOf,
	openSignIn,
	siteOf,
	startSignIn,
	timeLeft,
	viewUrl,
} from "./signIn";

type State =
	| { kind: "opening" }
	| { kind: "open"; signIn: SigningIn }
	| { kind: "ended" }
	| { kind: "failed"; message: string };

const TO_SETTINGS = { view: "settings", section: "sources" } as const;
// How long Copy waits after what the window copied changes.
const SETTLE_MS = 1000;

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
		return {
			kind: "failed",
			message:
				failure instanceof ApiError ? failure.message : t("error.unknown"),
		};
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
	const rfb = useRef<RFB | null>(null);
	// What the window copied last, null until it copies.
	const [copied, setCopied] = useState<string | null>(null);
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
					rfb={rfb}
					onClosed={closed}
					onCopied={setCopied}
					onLeave={() => bar.current?.querySelector("button")?.focus()}
				/>
			)}
			<TypeBox rfb={rfb} />
			{copied !== null && <CopiedBox text={copied} />}
		</>
	);
}

/** The browser's window, drawn by noVNC's client from the view relay. */
function Screen({
	rfb,
	onClosed,
	onCopied,
	onLeave,
}: {
	rfb: { current: RFB | null };
	onClosed: () => void;
	/** The text the window put in its clipboard. */
	onCopied: (text: string) => void;
	/** F6: the window takes every other key, Tab included. */
	onLeave: () => void;
}) {
	const target = useRef<HTMLDivElement>(null);
	const leaveHint = useId();
	const closedRef = useRef(onClosed);
	closedRef.current = onClosed;
	const copiedRef = useRef(onCopied);
	copiedRef.current = onCopied;

	useEffect(() => {
		if (!target.current) return;
		const client = new RFB(target.current, viewUrl(location), {
			shared: true,
		});
		client.scaleViewport = true;
		client.background = "transparent";
		let isLeaving = false;
		// Keys sent while it connects would be lost: the Type box waits.
		client.addEventListener("connect", () => {
			if (!isLeaving) rfb.current = client;
		});
		client.addEventListener("disconnect", () => {
			if (!isLeaving) closedRef.current();
		});
		// Shown, never put in the device's clipboard by itself: a page in the
		// browser can copy too.
		client.addEventListener("clipboard", (event) => {
			const text = (event as CustomEvent<{ text: unknown }>).detail?.text;
			if (!isLeaving && typeof text === "string") copiedRef.current(text);
		});
		return () => {
			isLeaving = true;
			rfb.current = null;
			client.disconnect();
		};
	}, [rfb]);

	return (
		<>
			<div
				ref={target}
				className={styles.screen}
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

/** What is typed or pasted here is typed into the field in focus in the
    browser's window: a phone's keyboard doesn't reach the window, and the
    window's Ctrl+V pastes the browser's own clipboard, not the device's. */
function TypeBox({ rfb }: { rfb: { current: RFB | null } }) {
	const [text, setText] = useState("");
	const send = (event?: FormEvent) => {
		event?.preventDefault();
		const client = rfb.current;
		if (!client || text === "") return;
		for (const keysym of keysymsOf(text)) client.sendKey(keysym, null);
		setText("");
	};
	return (
		<form className={styles.type} onSubmit={send}>
			<TextField
				label={t("signIn.type")}
				value={text}
				onChange={setText}
				autoComplete="off"
				autoCorrect="off"
				spellCheck="false"
			/>
			<Button type="submit" isDisabled={text === ""}>
				{t("signIn.send")}
			</Button>
			<p className={styles.help}>{t("signIn.typeHelp")}</p>
		</form>
	);
}

/** What the window copied last, with Copy to put it in the device's
    clipboard. The field can be selected too, where Copy needs https. Copy
    waits a moment after each change: a page in the browser could otherwise
    swap the text just before the press. */
function CopiedBox({ text }: { text: string }) {
	// The text that has stayed unchanged for SETTLE_MS.
	const [settled, setSettled] = useState<string | null>(null);
	useEffect(() => {
		const timer = setTimeout(() => setSettled(text), SETTLE_MS);
		return () => clearTimeout(timer);
	}, [text]);
	return (
		<div className={styles.type}>
			<TextField
				label={t("signIn.copied")}
				value={text}
				isReadOnly
				isMultiline
			/>
			<Button
				isDisabled={settled !== text}
				onPress={() => copyText(text, t("reader.copied"))}
			>
				{t("reader.copy")}
			</Button>
		</div>
	);
}
