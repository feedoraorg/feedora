#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Checks the image built as ghcr.io/feedoraorg/feedora:latest: its SQLite and
# time zones, no setuid or setgid file, then a start with compose.yaml as it is,
# with no variable set.
set -euo pipefail

docker run --rm ghcr.io/feedoraorg/feedora:latest python -c "
import sqlite3, zoneinfo
print('SQLite', sqlite3.sqlite_version)
assert sqlite3.sqlite_version_info >= (3, 43), 'SQLite is older than 3.43'
print(len(zoneinfo.available_timezones()), 'time zones')
zoneinfo.ZoneInfo('Europe/Paris')
"

privileged=$(docker run --rm --user 0 --entrypoint find ghcr.io/feedoraorg/feedora:latest / -xdev -type f -perm /6000)
if [[ -n $privileged ]]; then
	echo "Setuid or setgid files in the image:" >&2
	echo "$privileged" >&2
	exit 1
fi

# The image compose.yaml names, which must not be pulled.
docker tag ghcr.io/feedoraorg/feedora:latest "$(docker compose config --images)"
trap 'docker compose logs' ERR
# Nothing stays running or kept on a self-hosted runner, which runs the next job
# on the same Docker.
trap 'docker compose down --volumes --timeout 5' EXIT
docker compose up --no-build --wait --wait-timeout 90
# The frontend build is in the image.
page=$(curl --fail --silent --show-error http://localhost:7755/)
grep --quiet '<div id="root">' <<<"$page"
