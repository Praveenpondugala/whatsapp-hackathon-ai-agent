"""Accepted messages survive a restart."""

import json
from dataclasses import asdict

from sqlalchemy import func, select

from app import inbox, whatsapp
from app.db import InboundEvent, SessionLocal

PHONE = "910000000901"


def saved() -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count(InboundEvent.id)))


def test_handled_messages_are_removed(chat):
    chat(PHONE).say("hi")
    assert saved() == 0


def test_unfinished_messages_are_replayed_at_startup(client, wa):
    msg = whatsapp.Inbound(phone=PHONE, message_id="wamid.left-over", text="hi")
    with SessionLocal() as db:
        db.add(InboundEvent(payload=json.dumps(asdict(msg))))
        db.commit()
    assert inbox.replay() == 1
    assert wa.texts_to(PHONE) and saved() == 0
