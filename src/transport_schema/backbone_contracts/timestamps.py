"""Timezone-aware timestamp parsing shared by contract validators."""
from datetime import datetime, timezone


def parse_timestamp(value: str) -> datetime:
    """Parse an aware timestamp as UTC; contract wire formats are schema-checked."""
    if not isinstance(value, str):
        raise ValueError('timestamp must be a string')

    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError as exc:
        raise ValueError('invalid timestamp') from exc

    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError('timestamp must have explicit timezone')

    return result.astimezone(timezone.utc)
