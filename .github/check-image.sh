#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Checks the image built as ghcr.io/feedoraorg/feedora:latest: its SQLite and
# time zones, no setuid or setgid file, a database compacted in a read-only
# container, then a start with compose.yaml as it is, with no variable set.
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

# SQLite's temporary files, as large as the database when it is compacted, go to
# the data's disk: with the website's recommended settings, /tmp is in memory.
docker run --rm --read-only --tmpfs /tmp:size=1m --volume /data ghcr.io/feedoraorg/feedora:latest python -c "
import sqlite3
db = sqlite3.connect('/data/check.db', isolation_level=None)
db.execute('CREATE TABLE filler (data BLOB)')
db.executemany('INSERT INTO filler VALUES (randomblob(1000000))', [()] * 30)
db.execute('VACUUM')
print('Compacted with a read-only root filesystem')
"

# The image compose.yaml names, which must not be pulled.
docker tag ghcr.io/feedoraorg/feedora:latest "$(docker compose config --images)"
trap 'docker compose logs' ERR
# Nothing stays running or kept after the check, wherever it runs.
trap 'docker compose down --volumes --timeout 5' EXIT
docker compose up --no-build --wait --wait-timeout 90
# The frontend build is in the image.
page=$(curl --fail --silent --show-error http://localhost:7755/)
grep --quiet '<div id="root">' <<<"$page"
