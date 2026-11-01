// Every ui/ component in its main states, for the accessibility checks of
// ui-kit.spec.ts. Its text is test data, so it doesn't go through t().
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "../../src/styles/tokens.css";
import "../../src/styles/fonts.css";
import "../../src/styles/global.css";
import { Button } from "../../src/ui/Button";
import { Dialog, DialogActions, DialogTrigger } from "../../src/ui/Dialog";
import { IconButton } from "../../src/ui/IconButton";
import { EllipsisIcon } from "../../src/ui/icons/icons";
import { Menu, MenuItem, MenuSeparator, MenuTrigger } from "../../src/ui/Menu";
import { Popover } from "../../src/ui/Popover";
import { UiProvider } from "../../src/ui/Provider";
import styles from "./UiKit.module.css";

function UiKit() {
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
								<p>Its 120 articles are deleted too, starred ones included.</p>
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
		</main>
	);
}

const root = document.getElementById("root");
if (!root) throw new Error("#root is missing from ui-kit.html");

createRoot(root).render(
	<StrictMode>
		<UiProvider>
			<UiKit />
		</UiProvider>
	</StrictMode>,
);
