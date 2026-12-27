# SPDX-License-Identifier: AGPL-3.0-only

"""Row ids as requests send them."""

from typing import Annotated

from pydantic import Field

# SQLite's largest integer; a larger one would fail in the query.
MAX_ID = 2**63 - 1
# In a path, a query or a body alike.
RowId = Annotated[int, Field(ge=1, le=MAX_ID)]
