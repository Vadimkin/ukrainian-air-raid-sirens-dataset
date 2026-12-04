"""All timestamps are stored as 'YYYY-MM-DD HH:MM:SS+00:00' (UTC, whole seconds).

That is the format already used in datasets/*.csv, and it sorts correctly as text.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Optional

_FRACTION = re.compile(r"\.\d+")


def parse_ts(value: Optional[str]) -> Optional[datetime]:
    """Parse ISO-8601 from the APIs ('2026-11-01T20:48:19.0983988Z', '2022-03-15T16:10:34Z')
    or the CSV format ('2022-03-15 16:10:34+00:00'). Fractions are dropped, result is UTC."""
    if not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    text = _FRACTION.sub("", text, count=1)
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0)


def fmt_ts(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return str(dt.astimezone(timezone.utc).replace(microsecond=0))


def norm_ts(value: Optional[str]) -> Optional[str]:
    return fmt_ts(parse_ts(value))


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def now_str() -> str:
    return fmt_ts(now_utc())
