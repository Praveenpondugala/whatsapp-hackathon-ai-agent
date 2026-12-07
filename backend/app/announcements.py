"""Announcements: a message from the organisers to chosen participants (routers/announcements.py).

An announcement that can't reach someone now (24-hour window closed, WhatsApp dropped it) is kept as a pending
notice in their delivery state (survey.get_state "notices") and sent when they next message us.
"""

from sqlalchemy.orm import Session

from . import outbound, survey
from .db import Announcement, User

REF_PREFIX = "a|"  # messages.ref of an announcement: a|<announcement_id>
NOTICES = "notices"
MAX_PENDING = 10  # oldest pending notices are dropped beyond this


def ref(announcement_id: int) -> str:
    return f"{REF_PREFIX}{announcement_id}"


def parse_ref(value: str | None) -> int | None:
    return int(value[len(REF_PREFIX):]) if value and value.startswith(REF_PREFIX) else None


def message(text: str) -> dict:
    return {"type": "text", "text": text}


def keep_pending(user: User, announcement_id: int) -> None:
    """Deliver this announcement when they next message us (caller holds user_lock and commits)."""
    pending = survey.get_state(user).get(NOTICES, [])
    if announcement_id not in pending:
        survey.set_state(user, NOTICES, (pending + [announcement_id])[-MAX_PENDING:])


def send(db: Session, user: User, ann: Announcement, out) -> str | bool | None:
    """Send and record one announcement (no lock needed). WhatsApp message id if accepted."""
    wid = out.put(user.phone, message(ann.text), outbound.BROADCAST)
    if wid:
        outbound.record(db, user.id, ann.text, outbound.BROADCAST, wid, ref=ref(ann.id))
        db.commit()
    return wid


def resend_pending(db: Session, user: User, out) -> None:
    """They messaged us: deliver announcements they missed (caller holds user_lock)."""
    pending = survey.get_state(user).get(NOTICES, [])
    if not pending:
        return
    survey.set_state(user, NOTICES, [])
    db.commit()
    for ann_id in pending:
        if (ann := db.get(Announcement, ann_id)) is not None and not send(db, user, ann, out):
            keep_pending(user, ann_id)
            db.commit()
