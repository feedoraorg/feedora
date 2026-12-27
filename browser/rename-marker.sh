#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-only
# Renames chromedriver's page marker. chromedriver adds globals named
# cdc_adoQpoasnfa76pfcZLmcfl_ + a type name (Array, Promise...) to every page it
# drives, and sites look for them: X refuses a real account's sign-in while
# they are there. The prefix becomes 26 random lowercase letters and "_", the
# same length, so the binary stays whole; a new name each build leaves no
# fixed one to list. A chromedriver without that prefix fails the build, so a
# changed marker is seen, not shipped.
set -eu

marker=cdc_adoQpoasnfa76pfcZLmcfl_
driver=$(readlink -f "${1:-/usr/bin/chromedriver}")
name=$(LC_ALL=C tr -dc a-z </dev/urandom | head -c 26)_

perl -0777 -pi -e '
	BEGIN { ($marker, $name) = splice @ARGV, 0, 2 }
	$count += s/\Q$marker\E/$name/g;
	END { unless ($count) { print STDERR "chromedriver holds no $marker\n"; $? = 1 } }
' "$marker" "$name" "$driver"

if grep -q "$marker" "$driver"; then
	echo "chromedriver still holds $marker" >&2
	exit 1
fi
