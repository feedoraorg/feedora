# SPDX-License-Identifier: AGPL-3.0-only

"""The sites a release can turn off, in one place (architecture §7.7).

To turn a site off, name it in `TURNED_OFF` and release: its addresses are
refused, its sources keep their articles and are no longer asked, and the app
says "Turned off in this version". Taking the name out turns it on again.
"""

from typing import Literal

TURNED_OFF: frozenset[Literal["X", "Facebook", "Reddit"]] = frozenset()
