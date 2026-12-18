"""Time handling. "Now" comes from data/meta.json, never from the system clock.

All times are compared as timezone-aware datetimes and written out in IST (+05:30).
India has no daylight saving, so a fixed offset is exact and needs no tz database.
"""

import re
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DMY_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
# A date-time must carry a time part; a bare date is not a moment in time.
_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$"
)


def parse_datetime(value: str) -> datetime:
    """Parse ISO-8601. 'Z' means UTC; a missing offset means IST (the app's timezone).

    Raises ValueError for anything else, including a bare date.
    """
    text = value.strip()
    if not _DATETIME_RE.match(text):
        raise ValueError(f"not an ISO-8601 date-time: {value!r}")
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    text = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", text)  # +0530 -> +05:30 (Python 3.10)
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=IST)
    return parsed


def parse_date(value: str) -> date:
    """Strict YYYY-MM-DD, used for tool arguments."""
    if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
        raise ValueError(f"not a YYYY-MM-DD date: {value!r}")
    return date.fromisoformat(value.strip())


def parse_data_date(value: str) -> date:
    """Lenient parse for dates in the dataset: ISO, or DD/MM/YYYY.

    The dataset mixes formats. '17/12/2026' can only be day-first, so day-first
    (the Indian convention) is applied to every slash date.
    """
    text = str(value).strip()
    if _DATE_RE.match(text):
        return date.fromisoformat(text)
    match = _DMY_RE.match(text)
    if match:
        day, month, year = (int(g) for g in match.groups())
        return date(year, month, day)
    raise ValueError(f"unrecognised date in data: {value!r}")


def to_ist_iso(moment: datetime) -> str:
    return moment.astimezone(IST).isoformat()
