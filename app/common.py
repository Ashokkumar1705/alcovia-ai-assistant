"""Small shared pieces: the error type every tool raises, and time helpers."""

import re
from datetime import date, datetime, timedelta, timezone

# The programme runs on India time (meta.json says Asia/Kolkata). IST has no
# daylight saving, so a fixed offset is exact and needs no tz database.
IST = timezone(timedelta(hours=5, minutes=30), "IST")

ERROR_CODES = ("forbidden", "not_found", "invalid_request", "needs_clarification")


class ToolError(Exception):
    """Raised anywhere inside a tool; turned into {"ok": false, "error": ...}."""

    def __init__(self, code: str, message: str):
        assert code in ERROR_CODES, code
        super().__init__(message)
        self.code = code
        self.message = message

    def to_json(self):
        error = {"code": self.code, "message": self.message}
        return {"ok": False, "error": error}


_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_datetime(value: str) -> datetime:
    """Parse an ISO 8601 date-time. A missing offset means IST (the app's zone).

    Raises ValueError for anything that is not a full date and time.
    """
    text = value.strip()
    if not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:[Zz]|[+-](?:[01]\d|2[0-3]):[0-5]\d)?", text
    ):
        raise ValueError("a date without a time")
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=IST)
    if parsed.year not in range(2, 9999):
        raise ValueError("Unsupported calendar year")
    return parsed.astimezone(IST)


def parse_date(value: str) -> date:
    """Parse a strict YYYY-MM-DD date. Raises ValueError otherwise."""
    if not _DATE_ONLY.match(value.strip()):
        raise ValueError("not YYYY-MM-DD")
    return date.fromisoformat(value.strip())


def iso_ist(moment: datetime) -> str:
    """Format a datetime the way the app shows it: ISO 8601 with +05:30."""
    return moment.astimezone(IST).replace(microsecond=0).isoformat()
