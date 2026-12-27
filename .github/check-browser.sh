#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Checks the signed-in browser image: no setuid or setgid file, then, without
# and with chromium.json as its seccomp profile, a WebDriver session from
# another container reads a page, any text is typed into it (a tab to the next
# field) and copied back through DevTools, chromedriver's page globals carry
# the image's own name, a page reads the time zone a session names, a page's
# Origin is refused, the VNC port answers, and
# accented characters typed over VNC reach a field.
set -euo pipefail

image=${1:-ghcr.io/feedoraorg/feedora-browser:latest}
network=feedora-browser-check
curl_image=curlimages/curl:8.11.1
busybox_image=busybox:1.37.0

privileged=$(docker run --rm --user 0 --entrypoint find "$image" / -xdev -type f -perm /6000)
if [[ -n $privileged ]]; then
	echo "Setuid or setgid files in the image:" >&2
	echo "$privileged" >&2
	exit 1
fi

cleanup() {
	docker rm --force browser-page browser >/dev/null 2>&1 || true
	docker network rm "$network" >/dev/null 2>&1 || true
}
trap cleanup EXIT
docker network create "$network" >/dev/null

# Run from another container on the network, as Feedora calls it.
# A failed request shows chromedriver's answer and the container's log.
webdriver() {
	local method=$1 path=$2 body=${3:-} answer
	if ! answer=$(docker run --rm --network "$network" "$curl_image" --fail-with-body --silent --show-error \
		--max-time 60 --request "$method" --header 'Content-Type: application/json' \
		${body:+--data "$body"} "http://feedora-browser:4444$path"); then
		echo "$method $path answered: $answer" >&2
		if [[ $path != /status ]]; then
			docker logs browser >&2
			# The same request again, to a chromedriver that logs what Chromium says.
			if [[ -n $body ]]; then
				echo "The same request to a verbose chromedriver:" >&2
				docker exec --detach browser chromedriver --port=9516 --allowed-ips= --allowed-origins=http://browser:9516 --verbose \
					--enable-chrome-logs --log-path=/tmp/chromedriver-check.log
				sleep 2
				docker run --rm --network "$network" "$curl_image" --silent --max-time 60 \
					--request "$method" --header 'Content-Type: application/json' \
					--data "$body" "http://browser:9516$path" >/dev/null || true
				docker exec browser tail -n 60 /tmp/chromedriver-check.log >&2 || true
			fi
		fi
		return 1
	fi
	echo "$answer"
}

for mode in default seccomp; do
	echo "== $mode seccomp profile"
	options=(--detach --name browser --network "$network" --network-alias feedora-browser --shm-size 2g --publish 127.0.0.1::5900)
	if [[ $mode == seccomp ]]; then
		options+=(--security-opt seccomp=chromium.json)
	fi
	docker run "${options[@]}" "$image" >/dev/null

	ready=false
	for _ in $(seq 30); do
		if webdriver GET /status 2>/dev/null | jq --exit-status '.value.ready' >/dev/null; then
			ready=true
			break
		fi
		sleep 1
	done
	if [[ $ready != true ]]; then
		docker logs browser
		echo "chromedriver didn't become ready" >&2
		exit 1
	fi

	if [[ $mode == seccomp ]]; then
		# Read whole first: grep stopping early would fail the pipe.
		logs=$(docker logs browser 2>&1)
		grep --quiet 'runs with its sandbox' <<<"$logs" \
			|| { docker logs browser; echo "Chromium's sandbox is off with chromium.json" >&2; exit 1; }
	fi

	session=$(webdriver POST /session '{"capabilities": {"alwaysMatch": {"goog:chromeOptions": {"binary": "/usr/bin/chromium", "args": ["--headless=new", "--user-data-dir=/profile"]}}}}' \
		| jq --raw-output '.value.sessionId')
	webdriver POST "/session/$session/url" '{"url": "data:text/html,<title>Check</title><p>Read by Feedora</p>"}' >/dev/null
	webdriver GET "/session/$session/source" | jq --raw-output '.value' | grep --quiet 'Read by Feedora'
	webdriver DELETE "/session/$session" >/dev/null

	# In a window, as Feedora opens it, Chromium names itself as Chrome on
	# Linux does, with nothing of Debian or of Feedora added.
	session=$(webdriver POST /session '{"capabilities": {"alwaysMatch": {"goog:chromeOptions": {"binary": "/usr/bin/chromium", "args": ["--user-data-dir=/profile"], "excludeSwitches": ["enable-automation"]}}}}' \
		| jq --raw-output '.value.sessionId')
	agent=$(webdriver POST "/session/$session/execute/sync" '{"script": "return navigator.userAgent", "args": []}' \
		| jq --raw-output '.value')
	# chromedriver's own page globals carry the name the image drew
	# (rename-marker.sh), none the cdc_ prefix sites look for.
	webdriver POST "/session/$session/url" '{"url": "data:text/html,<title>Check</title>"}' >/dev/null
	globals=$(webdriver POST "/session/$session/execute/sync" '{"script": "return Object.getOwnPropertyNames(window).filter((name) => /^(cdc_|[a-z]{26}_[A-Z])/.test(name))", "args": []}' \
		| jq --compact-output '.value')
	webdriver DELETE "/session/$session" >/dev/null
	echo "chromedriver's globals: $globals"
	if jq --exit-status 'any(startswith("cdc_")) or length == 0' <<<"$globals" >/dev/null; then
		echo "Pages don't show chromedriver's globals under the image's own name" >&2
		exit 1
	fi
	echo "User-Agent: $agent"
	if ! grep --quiet --extended-regexp '^Mozilla/5\.0 \(X11; Linux x86_64\) AppleWebKit/537\.36 \(KHTML, like Gecko\) Chrome/[0-9]+\.0\.0\.0 Safari/537\.36$' <<<"$agent"; then
		echo "Chromium's User-Agent isn't Chrome's own" >&2
		exit 1
	fi

	# The zone a session names (webdriver.py) is Chromium's, with its offsets
	# (chromium-time-zone); without one, or with one that isn't a zone's name,
	# Chromium keeps the container's UTC (named UTC or Etc/UTC).
	zone_script='{"script": "return [Intl.DateTimeFormat().resolvedOptions().timeZone, new Date(Date.UTC(2026, 0, 15)).getTimezoneOffset(), new Date(Date.UTC(2026, 6, 15)).getTimezoneOffset()].join(\" \")", "args": []}'
	for case in 'Europe/Paris:^Europe/Paris -60 -120$' 'x;y:^(Etc/)?UTC 0 0$' ':^(Etc/)?UTC 0 0$'; do
		named=${case%%:*}
		session=$(webdriver POST /session "$(jq --null-input --compact-output --arg zone "$named" \
			'{capabilities: {alwaysMatch: {"goog:chromeOptions": {binary: "/usr/bin/chromium", args: (["--user-data-dir=/profile"] + (if $zone == "" then [] else ["--feedora-time-zone=" + $zone] end))}}}}')" \
			| jq --raw-output '.value.sessionId')
		webdriver POST "/session/$session/url" '{"url": "data:text/html,<title>Check</title>"}' >/dev/null
		zone=$(webdriver POST "/session/$session/execute/sync" "$zone_script" | jq --raw-output '.value')
		webdriver DELETE "/session/$session" >/dev/null
		echo "Time zone named ${named:-(none)}: $zone"
		if ! grep --quiet --extended-regexp "${case#*:}" <<<"$zone"; then
			echo "Chromium's time zone doesn't match ${case#*:}" >&2
			exit 1
		fi
	done

	# Typed and copied as the Sign in page does it, through DevTools (sign_in.py):
	# any character goes in, a tab moves to the next field, and what the window
	# copies comes back as it was.
	first='Żółć 中文 😀'
	second='l’été — ok'
	session=$(webdriver POST /session '{"capabilities": {"alwaysMatch": {"goog:chromeOptions": {"binary": "/usr/bin/chromium", "args": ["--user-data-dir=/profile", "--window-size=1280,800", "--disable-blink-features=AutomationControlled"], "excludeSwitches": ["enable-automation"]}}}}' \
		| jq --raw-output '.value.sessionId')
	cdp() {
		webdriver POST "/session/$session/goog/cdp/execute" "$(jq --null-input --compact-output \
			--arg cmd "$1" --argjson params "$2" '{cmd: $cmd, params: $params}')"
	}
	insert() {
		cdp Input.insertText "$(jq --null-input --compact-output --arg text "$1" '{text: $text}')" >/dev/null
	}
	key() {
		cdp Input.dispatchKeyEvent "$1" >/dev/null
	}
	# Served on localhost in the browser's own network, a secure context as
	# https sites are: the clipboard is only there.
	page=$(mktemp -d)
	echo '<input autofocus><input>' >"$page/index.html"
	chmod -R a+rX "$page"
	docker run --detach --name browser-page --network container:browser --volume "$page:/www:ro" \
		"$busybox_image" httpd -f -p 127.0.0.1:8000 -h /www >/dev/null
	sleep 1
	webdriver POST "/session/$session/url" '{"url": "http://localhost:8000/"}' >/dev/null
	insert "$first"
	key '{"type": "keyDown", "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9, "text": "\t"}'
	key '{"type": "keyUp", "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9}'
	insert "$second"
	typed=$(webdriver POST "/session/$session/execute/sync" '{"script": "const [a, b] = document.querySelectorAll(\"input\"); b.select(); return [a.value, b.value]", "args": []}' \
		| jq --compact-output '.value')
	key '{"type": "keyDown", "key": "c", "code": "KeyC", "windowsVirtualKeyCode": 67, "modifiers": 2, "commands": ["copy"]}'
	key '{"type": "keyUp", "key": "c", "code": "KeyC", "windowsVirtualKeyCode": 67, "modifiers": 2}'
	frame=$(cdp Page.getFrameTree '{}' | jq --compact-output '.value.frameTree.frame')
	cdp Browser.grantPermissions "$(jq --compact-output '{permissions: ["clipboardReadWrite"], origin: .securityOrigin}' <<<"$frame")" >/dev/null
	world=$(cdp Page.createIsolatedWorld "$(jq --compact-output '{frameId: .id, worldName: "feedora"}' <<<"$frame")" \
		| jq --raw-output '.value.executionContextId')
	copied=$(cdp Runtime.evaluate "{\"expression\": \"navigator.clipboard.readText()\", \"contextId\": $world, \"awaitPromise\": true, \"returnByValue\": true}" \
		| jq --compact-output '.value')
	cdp Browser.resetPermissions '{}' >/dev/null
	webdriver DELETE "/session/$session" >/dev/null
	docker rm --force browser-page >/dev/null
	rm -rf "$page"
	want=$(jq --null-input --compact-output --arg a "$first" --arg b "$second" '[$a, $b]')
	if [[ $typed != "$want" || $(jq --raw-output '.result.value' <<<"$copied") != "$second" ]]; then
		echo "Typed $want, the fields hold $typed" >&2
		echo "Copied $second, the clipboard gave $copied" >&2
		exit 1
	fi

	# The service's name until 0.8: chromedriver refuses a name it isn't given.
	if ! docker run --rm --network "$network" "$curl_image" --fail --silent --max-time 10 \
		http://browser:4444/status >/dev/null; then
		echo "chromedriver refused the service's former name" >&2
		exit 1
	fi

	# A page in Chromium sends its own Origin: chromedriver must refuse it, so
	# no page can drive the browser from inside the container.
	if docker run --rm --network "$network" "$curl_image" --fail --silent --max-time 10 \
		--header 'Origin: https://example.com' http://feedora-browser:4444/status >/dev/null; then
		echo "chromedriver answered a request with a page's Origin" >&2
		exit 1
	fi

	banner=$(docker run --rm --network "$network" "$curl_image" --silent --max-time 3 telnet://browser:5900 </dev/null | head -c 12 || true)
	if [[ $banner != RFB* ]]; then
		docker logs browser
		echo "VNC didn't answer on 5900 (got: $banner)" >&2
		exit 1
	fi

	# Typed over VNC as the Sign in page does, in both of its spellings, each
	# character reaches the field the first time: a key added to the keymap
	# while Chromium runs loses its first press.
	vnc_port=$(docker port browser 5900/tcp | head -n 1 | cut -d : -f 2)
	text='àâäçéèêëîïôöùûüÿæœÀÂÄÇÉÈÊËÎÏÔÖÙÛÜŸÆŒ«»‹›’‘“”„‚…–—€°¿¡ßẞñÑ×÷©®™•†‡ Déjà vu'
	session=$(webdriver POST /session '{"capabilities": {"alwaysMatch": {"goog:chromeOptions": {"binary": "/usr/bin/chromium", "args": ["--user-data-dir=/profile"], "excludeSwitches": ["enable-automation"]}}}}' \
		| jq --raw-output '.value.sessionId')
	webdriver POST "/session/$session/window/rect" '{"x": 0, "y": 0, "width": 1280, "height": 800}' >/dev/null
	webdriver POST "/session/$session/url" '{"url": "data:text/html,<body style=\"margin:0\"><textarea autofocus style=\"width:100vw;height:100vh\"></textarea>"}' >/dev/null
	for spelling in novnc type-box; do
		webdriver POST "/session/$session/execute/sync" '{"script": "const field = document.querySelector(\"textarea\"); field.value = \"\"; field.focus()", "args": []}' >/dev/null
		python3 -I .github/vnc-type.py 127.0.0.1 "$vnc_port" "$spelling" "$text"
		sleep 1
		typed=$(webdriver POST "/session/$session/execute/sync" '{"script": "return document.querySelector(\"textarea\").value", "args": []}' \
			| jq --raw-output '.value')
		if [[ $typed != "$text" ]]; then
			echo "Typed over VNC ($spelling): $text" >&2
			echo "The field got:            $typed" >&2
			webdriver POST "/session/$session/execute/sync" '{"script": "return {focus: document.hasFocus(), active: document.activeElement.tagName}", "args": []}' >&2
			exit 1
		fi
	done

	# The address bar is the browser's own, out of DevTools' reach: with the
	# keyboard there, the page says it lost the focus (asked as sign_in.py asks
	# it), and keys on the screen reach the bar (screen.py).
	python3 -I .github/vnc-type.py 127.0.0.1 "$vnc_port" type-box 'chrome://version/' --bar
	frame=$(cdp Page.getFrameTree '{}' | jq --compact-output '.value.frameTree.frame')
	world=$(cdp Page.createIsolatedWorld "$(jq --compact-output '{frameId: .id, worldName: "feedora"}' <<<"$frame")" \
		| jq '.value.executionContextId')
	focus=$(cdp Runtime.evaluate "{\"expression\": \"document.hasFocus()\", \"contextId\": $world, \"returnByValue\": true}" \
		| jq '.value.result.value')
	python3 -I .github/vnc-type.py 127.0.0.1 "$vnc_port" type-box $'\n' --no-click
	sleep 1
	url=$(webdriver GET "/session/$session/url" | jq --raw-output '.value')
	if [[ $focus != false || $url != chrome://version/ ]]; then
		echo "With the keyboard in the address bar, the page has the focus: $focus" >&2
		echo "Typed chrome://version/ there, the window shows $url" >&2
		exit 1
	fi
	webdriver DELETE "/session/$session" >/dev/null

	[[ $(docker exec browser id -u) == 1200 ]]
	docker rm --force browser >/dev/null
	echo "ok"
done
