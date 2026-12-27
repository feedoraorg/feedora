#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# Starts the screen, its VNC server and chromedriver, and stops the container
# when any of them stops, so that its restart policy starts them again.
# Feedora opens Chromium through chromedriver; nothing here opens a page.
set -euo pipefail

if unshare --user --map-root-user --pid --net --fork true 2>/dev/null; then
	echo "Chromium runs with its sandbox."
else
	echo "Chromium runs without its sandbox: start the container with chromium.json as its seccomp profile to keep it."
fi
echo "Chromium $(cat /etc/chromium-version)"

# Left by a run of this container that was stopped mid-session: a restarted
# container keeps its files, and its new processes can reuse the old PIDs.
rm -f /profile/SingletonLock /profile/SingletonSocket /profile/SingletonCookie
rm -f /tmp/.X99-lock /tmp/.X11-unix/X99

# -noreset: the server would otherwise reset its keymap when xkbcomp leaves.
Xvfb :99 -screen 0 1280x800x24 -nolisten tcp -noreset &
xvfb=$!
tries=0
while [[ ! -S /tmp/.X11-unix/X99 ]]; do
	tries=$((tries + 1))
	if ! kill -0 "$xvfb" 2>/dev/null || [[ $tries -gt 100 ]]; then
		echo "The screen didn't start." >&2
		exit 1
	fi
	sleep 0.1
done

# Accented letters and typographic marks get keys before anything reads the
# keymap (see keymap.xkb); -add_keysyms still adds any other character.
xkbcomp -w 0 /etc/feedora-browser/keymap.xkb "$DISPLAY"

# -add_keysyms: a character the keymap lacks (ą, an emoji) is typed too, though
# Chromium may miss its first press.
# -noprimary: only what is copied goes to the view, not each selection.
x11vnc -display :99 -rfbport 5900 -forever -shared -nopw -noxdamage -add_keysyms -noprimary -quiet &
x11vnc=$!

# Answers only on the compose network (compose.yaml publishes no port), and
# only to requests without a page's Origin or with the service's own: a page
# Chromium opens can't drive chromedriver from inside the container. The name
# asked for must be one of these too: `browser` was the service's until 0.8.
chromedriver --port=4444 --allowed-ips= \
	--allowed-origins="${FEEDORA_BROWSER_ORIGINS:-http://feedora-browser:4444,http://browser:4444}" &
chromedriver=$!

trap 'kill "$xvfb" "$x11vnc" "$chromedriver" 2>/dev/null; exit 0' TERM INT
status=0
wait -n "$xvfb" "$x11vnc" "$chromedriver" || status=$?
echo "A process of the browser stopped (status $status); the container stops." >&2
kill "$xvfb" "$x11vnc" "$chromedriver" 2>/dev/null || true
exit 1
