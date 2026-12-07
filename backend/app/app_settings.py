"""Dashboard settings shared by every admin: app name, event name, the WhatsApp number and the QR code's
pre-filled message."""

from sqlalchemy.orm import Session

from . import settings_store
from .config import get_settings

DEFAULTS = {
    "app_name": "Hackathon",
    "event_name": "",  # empty = not set in the dashboard yet: EVENT_NAME from the environment is used
    "whatsapp_number": "",
    "qr_message": "Register for this hackathon",
}


def get(db: Session) -> dict:
    values = settings_store.load(db, DEFAULTS)
    values["event_name"] = values["event_name"] or get_settings().event_name
    return values


def event_name(db: Session) -> str:
    """The event's name as participants see it in WhatsApp messages ({event})."""
    return settings_store.get_one(db, "event_name") or get_settings().event_name


def update(db: Session, patch: dict) -> dict:
    clean = {k: (v.strip() if isinstance(v, str) else v) for k, v in patch.items() if v is not None}
    settings_store.save(db, clean, allowed=set(DEFAULTS))
    return get(db)
