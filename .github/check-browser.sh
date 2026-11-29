#!/usr/bin/env bash
# Checks the signed-in browser image: no setuid or setgid file, then, without
# and with chromium.json as its seccomp profile, a WebDriver session from
# another container reads a page, a page's Origin is refused, and the VNC port
# answers.
set -euo pipefail

image=${1:-ghcr.io/feedoraorg/feedora-browser:latest}
network=feedora-browser-check
curl_image=curlimages/curl:8.11.1

privileged=$(docker run --rm --user 0 --entrypoint find "$image" / -xdev -type f -perm /6000)
if [[ -n $privileged ]]; then
	echo "Setuid or setgid files in the image:" >&2
	echo "$privileged" >&2
	exit 1
fi

cleanup() {
	docker rm --force browser >/dev/null 2>&1 || true
	docker network rm "$network" >/dev/null 2>&1 || true
}
trap cleanup EXIT
docker network create "$network" >/dev/null

# Run from another container on the network, as Feedora calls it.
webdriver() {
	local method=$1 path=$2 body=${3:-}
	docker run --rm --network "$network" "$curl_image" --fail-with-body --silent --show-error \
		--max-time 60 --request "$method" --header 'Content-Type: application/json' \
		${body:+--data "$body"} "http://browser:4444$path"
}

for mode in default seccomp; do
	echo "== $mode seccomp profile"
	options=(--detach --name browser --network "$network" --shm-size 2g)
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
	webdriver DELETE "/session/$session" >/dev/null
	echo "User-Agent: $agent"
	if ! grep --quiet --extended-regexp '^Mozilla/5\.0 \(X11; Linux x86_64\) AppleWebKit/537\.36 \(KHTML, like Gecko\) Chrome/[0-9]+\.0\.0\.0 Safari/537\.36$' <<<"$agent"; then
		echo "Chromium's User-Agent isn't Chrome's own" >&2
		exit 1
	fi

	# A page in Chromium sends its own Origin: chromedriver must refuse it, so
	# no page can drive the browser from inside the container.
	if docker run --rm --network "$network" "$curl_image" --fail --silent --max-time 10 \
		--header 'Origin: https://example.com' http://browser:4444/status >/dev/null; then
		echo "chromedriver answered a request with a page's Origin" >&2
		exit 1
	fi

	banner=$(docker run --rm --network "$network" "$curl_image" --silent --max-time 3 telnet://browser:5900 </dev/null | head -c 12 || true)
	if [[ $banner != RFB* ]]; then
		docker logs browser
		echo "VNC didn't answer on 5900 (got: $banner)" >&2
		exit 1
	fi

	[[ $(docker exec browser id -u) == 1200 ]]
	docker rm --force browser >/dev/null
	echo "ok"
done
