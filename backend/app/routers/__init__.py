"""HTTP routes, one module per area. Admin routers require a valid admin token on every route."""

from fastapi import APIRouter, Depends, HTTPException

from .. import whatsapp
from ..auth import require_admin


def admin_router(tag: str) -> APIRouter:
    return APIRouter(prefix="/api/admin", tags=[tag], dependencies=[Depends(require_admin)])


def require_whatsapp() -> None:
    """Sends to participants need the WhatsApp Cloud API credentials."""
    if not whatsapp.is_configured():
        raise HTTPException(400, "WhatsApp is not configured on the backend")
