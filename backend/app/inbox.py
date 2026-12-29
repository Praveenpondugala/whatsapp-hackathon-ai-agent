"""Incoming WhatsApp messages are saved before the webhook answers 200, and deleted once handled.

Meta never re-sends an acknowledged message, so anything still waiting in the in-memory queue when the
server stops or crashes would be lost. Saved rows are replayed at the next start. A message that was
already being handled at the moment of a crash is not repeated (inbound.handle skips it by message id), so
nobody is sent the same reply twice. Replay assumes one server process (start.sh's default).
"""

import json
import logging
from dataclasses import asdict

from sqlalchemy import delete, select

from . import whatsapp
from .db import InboundEvent, SessionLocal
from .inbound import process_webhook_message
from .workers import inbound_queue

log = logging.getLogger(__name__)


def _process(event_id: int, msg: whatsapp.Inbound) -> None:
    process_webhook_message(msg)  # handles its own errors (the participant is asked to try again)
    with SessionLocal() as db:
        db.execute(delete(InboundEvent).where(InboundEvent.id == event_id))
        db.commit()


def accept(messages: list[whatsapp.Inbound]) -> None:
    """Save the messages in one transaction, then queue them. Raises if they can't be saved, so the
    webhook fails and Meta delivers them again."""
    if not messages:
        return
    with SessionLocal() as db:
        rows = [InboundEvent(payload=json.dumps(asdict(m))) for m in messages]
        db.add_all(rows)
        db.commit()
        ids = [r.id for r in rows]
    for event_id, msg in zip(ids, messages, strict=True):
        inbound_queue.submit(msg.phone, _process, event_id, msg)


def replay() -> int:
    """At startup: queue what a previous process accepted but didn't finish, oldest first."""
    with SessionLocal() as db:
        saved = [(r.id, r.payload) for r in db.scalars(select(InboundEvent).order_by(InboundEvent.id))]
    for event_id, payload in saved:
        msg = whatsapp.Inbound(**json.loads(payload))
        inbound_queue.submit(msg.phone, _process, event_id, msg)
    if saved:
        log.info("replaying %d messages left from the last run", len(saved))
    return len(saved)
