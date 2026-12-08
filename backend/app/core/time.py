from datetime import datetime, timezone


def utcnow() -> datetime:
    """Timezone-aware current UTC time. All stored times are UTC."""
    return datetime.now(timezone.utc)
