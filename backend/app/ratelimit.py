"""Per-participant rate limits stored in the database (rate_events), so they hold across processes.

Callers hold the participant's user_lock (inbound.handle), so counting and recording can't race for one key.
"""

from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .db import RateEvent, utcnow


def count(db: Session, key: str, window: timedelta) -> int:
    since = utcnow() - window
    return db.scalar(select(func.count(RateEvent.id)).where(RateEvent.key == key, RateEvent.created_at >= since)) or 0


def record(db: Session, key: str, window: timedelta) -> None:
    """Count one event for key, and drop this key's events that are older than the window. Caller commits."""
    db.execute(delete(RateEvent).where(RateEvent.key == key, RateEvent.created_at < utcnow() - window))
    db.add(RateEvent(key=key))


def allow(db: Session, key: str, limit: int, window: timedelta) -> bool:
    """True (and the event is counted) if key had fewer than `limit` events in the window. limit <= 0 = no limit."""
    if limit <= 0:
        return True
    if count(db, key, window) >= limit:
        return False
    record(db, key, window)
    return True
