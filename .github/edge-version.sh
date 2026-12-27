#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Prints the edge version of the commit checked out, X.Y.Z-edge.N: the minor
# after the newest stable release tag, then the number of commits up to it, so
# a later commit on main always has a higher N. Needs the whole history and
# the tags (actions/checkout with fetch-depth: 0).
set -euo pipefail

newest=$(git tag --list 'v*' --sort=-version:refname \
  | grep -E '^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$' | head -n 1 || true)
if [[ -z $newest ]]; then
  next=0.1.0
else
  IFS=. read -r major minor _ <<<"${newest#v}"
  next=$major.$((minor + 1)).0
fi
echo "$next-edge.$(git rev-list --count HEAD)"
