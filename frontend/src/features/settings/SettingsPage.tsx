import {
	lazy,
	type ReactNode,
	Suspense,
	useEffect,
	useRef,
	useState,
} from "react";
import { goBack, routeUrl } from "../../app/router";
import { t } from "../../lib/i18n";
import { useMediaQuery } from "../../lib/media";
import { Button } from "../../ui/Button";
import { IconButton } from "../../ui/IconButton";
import {
	AlertIcon,
	ArrowLeftIcon,
	BookOpenIcon,
	GlobeIcon,
	HeadphonesIcon,
	PaletteIcon,
	PlugIcon,
	RssIcon,
	SparklesIcon,
	UserIcon,
} from "../../ui/icons/icons";
import { NavLink } from "../../ui/NavLink";
import styles from "./Settings.module.css";
import { SECTIONS, type Section, sectionOf } from "./sections";

// The sections' settings aren't part of the initial bundle, the menu is: the
// menu is what a phone shows first. They load when Settings opens, or once the
// browser is idle.
export const loadSections = () => import("./SettingsSections");
const SectionContent = lazy(() =>
	loadSections().then(
		(module) => ({ default: module.SectionContent }),
		() => ({ default: LoadFailed }),
	),
);

/** A part's code couldn't load: a new version may have replaced it. */
export function LoadFailed() {
	return (
		<div className={styles.failed}>
			<p>{t("settings.loadFailed")}</p>
			<Button onPress={() => location.reload()}>{t("banner.reload")}</Button>
		</div>
	);
}

/** The header of the page, from the shell: the sidebar button, the page's
    name, `controls` at the end and, on a phone, `back` instead of the sidebar
    button. */
export type PageHeader = (controls?: ReactNode, back?: ReactNode) => ReactNode;

export type SettingsPageProps = {
	/** The URL's hash: the open section, if it names one. */
	section: string;
	header: PageHeader;
};

const ICONS: Record<Section, () => ReactNode> = {
	reading: BookOpenIcon,
	sources: RssIcon,
	providers: PlugIcon,
	models: SparklesIcon,
	audio: HeadphonesIcon,
	appearance: PaletteIcon,
	language: GlobeIcon,
	account: UserIcon,
	danger: AlertIcon,
};

// The width below which the menu and a section replace each other, as in
// Settings.module.css.
const PHONE = "(width < 768px)";
const SAVED_FOR = 1500;

/** Settings: a menu of sections and the open one, which a wide screen shows
    side by side, the first section when none is open. On a phone the menu
    comes first and a section replaces it. Every change saves at once. */
export function SettingsPage({ section: hash, header }: SettingsPageProps) {
	const open = sectionOf(hash);
	const shown = open ?? SECTIONS[0];
	// "Saved" shows for a moment after each change, cleared first so that
	// screen readers announce it again.
	const [saves, setSaves] = useState(0);
	const [isSaved, setSaved] = useState(false);
	useEffect(() => {
		if (saves === 0) return;
		setSaved(false);
		const frame = requestAnimationFrame(() => setSaved(true));
		const timer = setTimeout(() => setSaved(false), SAVED_FOR);
		return () => {
			cancelAnimationFrame(frame);
			clearTimeout(timer);
		};
	}, [saves]);

	// On a phone the menu and the section replace each other, which drops the
	// focus: it goes to the section's heading, and back to the section's link.
	const isPhone = useMediaQuery(PHONE);
	const headingRef = useRef<HTMLHeadingElement>(null);
	const navRef = useRef<HTMLElement>(null);
	const previous = useRef(open);
	useEffect(() => {
		const left = previous.current;
		previous.current = open;
		if (!isPhone || left === open) return;
		if (open) headingRef.current?.focus();
		else
			navRef.current
				?.querySelector<HTMLElement>(`[href="${sectionUrl(left ?? "")}"]`)
				?.focus();
	}, [open, isPhone]);

	const saved = (
		<span role="status" className={styles.saved}>
			{isSaved ? t("settings.saved") : ""}
		</span>
	);
	const back = open && (
		<IconButton
			label={t("settings.all")}
			icon={<ArrowLeftIcon />}
			// The system Back: the section list, or back where Settings opened from.
			onPress={() => goBack({ view: "settings", section: "" })}
		/>
	);

	return (
		<>
			{header(saved, back)}
			<div className={styles.body} data-open={open ? "section" : "menu"}>
				<nav
					ref={navRef}
					className={styles.nav}
					aria-label={t("settings.sections")}
				>
					<ul className={styles.menu}>
						{SECTIONS.map((section) => {
							const Icon = ICONS[section];
							return (
								<li key={section}>
									<NavLink
										href={sectionUrl(section)}
										// Beside a section, another takes its place: Back leaves
										// Settings (product.md, Back).
										routerOptions={isPhone ? undefined : REPLACE}
										icon={<Icon />}
										// A phone shows the menu alone until a section opens.
										isCurrent={section === (isPhone ? open : shown)}
									>
										{t(`settings.${section}`)}
									</NavLink>
								</li>
							);
						})}
					</ul>
				</nav>
				<section className={styles.content} aria-labelledby={`${shown}-title`}>
					<h2
						ref={headingRef}
						id={`${shown}-title`}
						className={styles.title}
						tabIndex={-1}
					>
						{t(`settings.${shown}`)}
					</h2>
					{/* Hidden behind a phone's menu, so not rendered there. */}
					{(open || !isPhone) && (
						<Suspense>
							<SectionContent
								section={shown}
								onSaved={() => setSaves((n) => n + 1)}
							/>
						</Suspense>
					)}
				</section>
			</div>
		</>
	);
}

const REPLACE = { replace: true };

function sectionUrl(section: Section | ""): string {
	return routeUrl({ view: "settings", section });
}
