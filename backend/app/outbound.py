"""Business-initiated sends (go-live push, question sets): the 24-hour window and parallel fan-out.

WhatsApp only delivers free-form / button messages within 24 hours of the participant's last message.
Outside that window the Cloud API still *accepts* the message (HTTP 200) and only reports error 131047
later in a status webhook, so the send call alone can't tell. We check the window ourselves from the
participant's last inbound message, so the admin sees up front who probably won't receive a broadcast;
the status webhook (inbound.handle_status) then records what actually happened to each message.
"""

import logging
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import whatsapp
from .config import get_settings
from .db import Message, utcnow

log = logging.getLogger(__name__)

SERVICE_WINDOW = timedelta(hours=24)

# What produced an outgoing message (messages.provider), besides an LLM provider's name or "rules".
BROADCAST = "broadcast"  # sent by an admin action to many participants: questions, go-live, announcements
SURVEY = "survey"        # replies about question-set answers ("answer saved", "all done")
TEAM = "team"            # team formation prompts and notices
TEMPLATE = "template"    # registration template messages

# Outcome of a broadcast for one participant (see summarize).
SENT = "sent"                      # accepted by WhatsApp while their 24-hour window is open
OUTSIDE_WINDOW = "outside_window"  # accepted, but their window has closed: WhatsApp will probably drop it
VIA_TEMPLATE = "via_template"      # window closed: the approved re-engagement template was sent instead
FAILED = "failed"
SKIPPED = "skipped"                # nothing to send to them any more (e.g. joined a team meanwhile)


def summarize(user_ids: list, results: list) -> dict:
    """Counts for the admin, one result per participant (None = an unexpected error, counted as failed)."""
    results = [r or FAILED for r in results]
    total = len(user_ids) - results.count(SKIPPED)
    outside = results.count(OUTSIDE_WINDOW)
    return {
        "total": total,
        "sent": results.count(SENT) + outside,
        "via_template": results.count(VIA_TEMPLATE),
        "failed": results.count(FAILED),
        "outside_window": outside,
    }


def reengagement_template() -> str:
    return get_settings().whatsapp_reengagement_template_name


def send_reengagement(db: Session, user) -> str:
    """Their 24-hour window has closed: send the approved re-engagement template (allowed any time). Whatever
    was meant for them is sent when they reply. Returns VIA_TEMPLATE or FAILED."""
    s = get_settings()
    wid = whatsapp.send_template(user.phone, s.whatsapp_reengagement_template_name, s.whatsapp_reengagement_template_lang)
    if not wid:
        return FAILED
    record(db, user.id, f"[template: {s.whatsapp_reengagement_template_name}]", BROADCAST, wid)
    db.commit()
    return VIA_TEMPLATE


def send_bulk(db: Session, user, message: dict) -> str:
    """Send one broadcast message (text / buttons / list) to a participant. Outside the 24-hour window the
    re-engagement template goes instead when one is configured (their reply then gets the pending prompt);
    otherwise WhatsApp accepts the message but drops it (OUTSIDE_WINDOW)."""
    in_window = in_service_window(db, user.id)
    if not in_window and reengagement_template():
        return send_reengagement(db, user)
    wid = whatsapp.send_message(user.phone, message, bulk=True)
    if not wid:
        return FAILED
    record(db, user.id, message.get("text", ""), BROADCAST, wid)
    db.commit()
    return SENT if in_window else OUTSIDE_WINDOW


def in_service_window(db: Session, user_id: int) -> bool:
    """True if the participant messaged us in the last 24 hours (WhatsApp will deliver our messages)."""
    last = db.scalar(select(func.max(Message.created_at)).where(Message.user_id == user_id, Message.role == "user"))
    if last is None:
        return False
    if last.tzinfo is None:  # SQLite returns naive datetimes
        last = last.replace(tzinfo=utcnow().tzinfo)
    return utcnow() - last < SERVICE_WINDOW


def record(db: Session, user_id: int, text: str, provider: str, wa_message_id=None, sources: str | None = None,
           ref: str | None = None) -> None:
    """Store an outgoing message with its WhatsApp id, so delivery reports can be matched to it."""
    wid = wa_message_id if isinstance(wa_message_id, str) and wa_message_id.startswith("wamid") else None
    db.add(Message(
        user_id=user_id, role="assistant", text=text, provider=provider, sources=sources,
        wa_message_id=wid, wa_status="accepted" if wid else None, ref=ref,
    ))


def fan_out(items: Iterable, fn: Callable, concurrency: int | None = None, on_done: Callable[[], None] | None = None) -> list:
    """fn(item) for every item on a bounded thread pool (each call must use its own DB session).
    Results keep the order of `items`; an exception in one call becomes None, not a failed broadcast.
    on_done() is called after each item (progress reporting)."""
    items = list(items)
    workers = max(1, min(concurrency or get_settings().broadcast_concurrency, len(items) or 1))

    def safe(item):
        try:
            return fn(item)
        except Exception:  # noqa: BLE001
            log.exception("broadcast to one participant failed")
            return None
        finally:
            if on_done:
                on_done()

    if workers == 1:
        return [safe(i) for i in items]
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="broadcast") as pool:
        return list(pool.map(safe, items))
