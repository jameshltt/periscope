"""Small parsing helpers shared by adapters."""

import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from app.ingestion.base import ParseError

_FRACTION = re.compile(r"\.(\d+)")


def to_decimal(value: Any) -> Decimal:
    """Convert an API value to Decimal without going through float."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        raise ParseError(f"not a number: {value!r}")
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(repr(value))
    if isinstance(value, str):
        try:
            return Decimal(value.strip())
        except InvalidOperation:
            raise ParseError(f"not a number: {value!r}") from None
    raise ParseError(f"not a number: {value!r}")


def parse_iso_datetime(value: str) -> datetime:
    """Parse ISO 8601 with 'Z' or an offset and any fraction length; return UTC."""
    if not isinstance(value, str) or not value:
        raise ParseError(f"not a timestamp: {value!r}")
    text = value.strip().replace("Z", "+00:00").replace("z", "+00:00")
    # datetime.fromisoformat before 3.11 accepts only 3 or 6 fraction digits.
    text = _FRACTION.sub(lambda m: "." + (m.group(1) + "000000")[:6], text, count=1)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ParseError(f"not a timestamp: {value!r}") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def from_unix(seconds: Any) -> datetime:
    return datetime.fromtimestamp(float(to_decimal(seconds)), tz=timezone.utc)
