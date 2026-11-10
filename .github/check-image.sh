#!/usr/bin/env bash
# Checks the image built as ghcr.io/feedoraorg/feedora:latest, the name
# compose.yaml runs: its SQLite and time zones, then a start with compose.yaml.
set -euo pipefail

docker run --rm ghcr.io/feedoraorg/feedora:latest python -c "
import sqlite3, zoneinfo
print('SQLite', sqlite3.sqlite_version)
assert sqlite3.sqlite_version_info >= (3, 43), 'SQLite is older than 3.43'
print(len(zoneinfo.available_timezones()), 'time zones')
zoneinfo.ZoneInfo('Europe/Paris')
"

export FEEDORA_PUBLIC_URL=http://localhost:8080
trap 'docker compose logs' ERR
docker compose up --no-build --wait --wait-timeout 90
# The frontend build is in the image.
page=$(curl --fail --silent --show-error http://localhost:8080/)
grep --quiet '<div id="root">' <<<"$page"
