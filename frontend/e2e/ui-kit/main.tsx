// SPDX-License-Identifier: AGPL-3.0-only

// Every ui/ component in its main states, for the accessibility checks of
// ui-kit.spec.ts. Its text is test data, so it doesn't go through t().
import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import "../../src/styles/tokens.css";
import "../../src/styles/fonts.css";
import "../../src/styles/global.css";
import { Banner } from "../../src/ui/Banner";
import { Button } from "../../src/ui/Button";
import { Checkbox } from "../../src/ui/Checkbox";
import {
	Dialog,
	DialogActions,
	DialogQuestion,
	DialogTrigger,
} from "../../src/ui/Dialog";
import { Drawer } from "../../src/ui/Drawer";
import { IconButton, IconLink, IconToggle } from "../../src/ui/IconButton";
import {
	EllipsisIcon,
	ExternalLinkIcon,
	InboxIcon,
	PanelLeftIcon,
	PauseIcon,
	RssIcon,
	StarIcon,
	ThumbsDownIcon,
	ThumbsUpIcon,
} from "../../src/ui/icons/icons";
import { Menu, MenuItem, MenuSeparator, MenuTrigger } from "../../src/ui/Menu";
import { NavLink } from "../../src/ui/NavLink";
import { Popover } from "../../src/ui/Popover";
import { UiProvider } from "../../src/ui/Provider";
import { RadioGroup } from "../../src/ui/RadioGroup";
import { SearchField } from "../../src/ui/SearchField";
import { SegmentedControl } from "../../src/ui/SegmentedControl";
import { Select } from "../../src/ui/Select";
import { Slider } from "../../src/ui/Slider";
import { Switch } from "../../src/ui/Switch";
import { Tabs } from "../../src/ui/Tabs";
import { TextField } from "../../src/ui/TextField";
import { Toasts } from "../../src/ui/Toast";
import { Toolbar } from "../../src/ui/Toolbar";
import { showToast } from "../../src/ui/toasts";
import styles from "./UiKit.module.css";

const themes = [
	{ id: "system", label: "System" },
	{ id: "light", label: "Light" },
	{ id: "dark", label: "Dark" },
] as const;

const languages = [
	{ id: "en", label: "English" },
	{ id: "fr", label: "French" },
] as const;

const filters = [
	{ id: "unread", label: "Unread" },
	{ id: "all", label: "All" },
] as const;

const intervals = [
	{ id: "15", label: "Every 15 minutes" },
	{ id: "30", label: "Every 30 minutes" },
	{ id: "60", label: "Every hour" },
] as const;

function UiKit() {
	const [theme, setTheme] = useState<(typeof themes)[number]["id"]>("system");
	const [unread, setUnread] = useState(12);
	const [filter, setFilter] =
		useState<(typeof filters)[number]["id"]>("unread");
	const [isDrawerOpen, setDrawerOpen] = useState(false);
	const [tab, setTab] = useState<"summary" | "discussion">("summary");
	const [position, setPosition] = useState(40);
	const navigation = (
		<nav aria-label="Views" className={styles.nav}>
			<SearchField label="Search articles" placeholder="Search" />
			<NavLink href="#stream" icon={<InboxIcon />} count={12} isCurrent>
				<span>Stream</span>
			</NavLink>
			<NavLink href="#starred" icon={<StarIcon />}>
				<span>Starred</span>
			</NavLink>
			<NavLink href="#weekly" icon={<RssIcon />} count={3}>
				<span>A weekly newsletter with a long name</span>
				<span role="img" aria-label="Paused">
					<PauseIcon />
				</span>
			</NavLink>
		</nav>
	);
	return (
		<main className={styles.page}>
			<h1>UI kit</h1>

			<section className={styles.row} aria-label="Buttons">
				<MenuTrigger>
					<IconButton label="More actions" icon={<EllipsisIcon />} />
					<Menu>
						<MenuItem>Mark all as read</MenuItem>
						<MenuItem>Edit source</MenuItem>
						<MenuSeparator />
						<MenuItem isDisabled>Delete source</MenuItem>
					</Menu>
				</MenuTrigger>
				<Button variant="primary">Save</Button>
				<Button>Cancel</Button>
				<Button isDisabled>Disabled</Button>
				<DialogTrigger>
					<Button>Details</Button>
					<Popover label="Details">
						<p>Fetched 12 minutes ago.</p>
					</Popover>
				</DialogTrigger>
				<DialogTrigger>
					<Button variant="danger">Delete source</Button>
					<Dialog title="Delete this source?" role="alertdialog">
						{(close) => (
							<>
								<DialogQuestion>
									Its 120 articles are deleted too, starred ones included.
								</DialogQuestion>
								<DialogActions>
									<Button onPress={close}>Cancel</Button>
									<Button variant="danger" onPress={close}>
										Delete
									</Button>
								</DialogActions>
							</>
						)}
					</Dialog>
				</DialogTrigger>
			</section>

			<Toolbar label="Article actions" className={styles.row}>
				<IconToggle label="Star" icon={<StarIcon />} defaultSelected />
				<IconToggle label="Like" icon={<ThumbsUpIcon />} />
				<IconToggle label="Dislike" icon={<ThumbsDownIcon />} isDisabled />
				<IconLink
					label="Open original"
					icon={<ExternalLinkIcon />}
					href="https://feedora.example.com/article"
				/>
			</Toolbar>

			<section className={styles.row} aria-label="Notices">
				<div role="status">
					<Banner action={{ label: "Reload", onPress: () => {} }}>
						New version available
					</Banner>
				</div>
				<p>{unread} unread</p>
				<Button
					onPress={() => {
						const before = unread;
						setUnread(0);
						showToast(`Marked ${before} articles as read`, {
							onUndo: () => setUnread(before),
						});
					}}
				>
					Mark all as read
				</Button>
				<Button onPress={() => showToast("Link copied")}>Copy link</Button>
			</section>

			<section className={styles.row} aria-label="Navigation">
				{navigation}
				<IconButton
					label="Show sidebar"
					icon={<PanelLeftIcon />}
					onPress={() => setDrawerOpen(true)}
				/>
				<Drawer
					label="Sources and views"
					isOpen={isDrawerOpen}
					onOpenChange={setDrawerOpen}
				>
					{navigation}
				</Drawer>
			</section>

			<section className={styles.fields} aria-label="Fields">
				<TextField label="Username" autoComplete="username" />
				<TextField
					label="Feed URL"
					placeholder="https://feedora.example.com/feed.xml"
					description="A feed, a website or a Hacker News link."
				/>
				<TextField
					label="Password"
					type="password"
					defaultValue="short"
					isInvalid
					errorMessage="At least 8 characters."
				/>
				<Select
					label="Check for new articles"
					options={intervals}
					defaultValue="30"
				/>
				<Select label="Summary language" options={languages} />
				<RadioGroup
					label="Theme"
					options={themes}
					value={theme}
					onChange={setTheme}
					orientation="horizontal"
				/>
				<SegmentedControl
					label="Show"
					options={filters}
					value={filter}
					onChange={setFilter}
				/>
				<Tabs
					label="Summaries"
					tabs={[
						{ id: "summary", label: "Summary" },
						{ id: "discussion", label: "Discussion" },
					]}
					selected={tab}
					onChange={setTab}
				>
					<p>
						{tab === "summary"
							? "The article in short."
							: "What commenters say."}
					</p>
				</Tabs>
				<Slider
					label="Position"
					value={position}
					max={100}
					valueText={`${position}%`}
					onChange={setPosition}
				/>
				<Switch defaultSelected>Hide articles older than 14 days</Switch>
				<Switch>Show unread counts</Switch>
				<Checkbox defaultSelected>Apple unveils its new chip</Checkbox>
				<Checkbox>Rain expected over the weekend</Checkbox>
			</section>
		</main>
	);
}

const root = document.getElementById("root");
if (!root) throw new Error("#root is missing from ui-kit.html");

createRoot(root).render(
	<StrictMode>
		<UiProvider>
			<UiKit />
			<Toasts />
		</UiProvider>
	</StrictMode>,
);
