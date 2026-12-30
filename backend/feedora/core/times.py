# SPDX-License-Identifier: AGPL-3.0-only

"""Times as requests send them."""

from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime


def _in_utc(value: datetime) -> datetime:
    try:
        return value.astimezone(UTC)
    except OverflowError:
        # Year 1 at +01:00 and year 9999 at -01:00 have no UTC time to store.
        raise ValueError("a time that UTC can't tell") from None


# In a query or a body alike.
RequestTime = Annotated[AwareDatetime, AfterValidator(_in_utc)]
