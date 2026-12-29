"""Unauthenticated routes: health, login, public branding and the WhatsApp webhook."""

import json
import logging
import secrets

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import app_settings, audit, inbox, llm, whatsapp
from ..auth import authenticate, create_token, login_limiter
from ..config import get_settings
from ..db import get_db
from ..inbound import process_status
from ..schemas import LoginIn
from ..workers import inbound_queue

log = logging.getLogger(__name__)
router = APIRouter()


def _refuse_in_demo() -> None:
    """A public demo without WhatsApp credentials has no business with webhook calls: anyone could post fake
    participants to it. (With credentials set, the signature check protects the webhook as usual.)"""
    cfg = get_settings()
    if cfg.demo_mode and not cfg.whatsapp_enabled:
        raise HTTPException(404, "Not found")


@router.get("/health", tags=["system"])
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        return JSONResponse({"status": "error", "database": "unreachable"}, status_code=503)
    return {"status": "ok", "queue": inbound_queue.stats(), "llm_skipped": llm.breaker.open_providers()}


@router.post("/api/auth/login", tags=["auth"])
def login(body: LoginIn, request: Request):
    login_limiter.check(request)
    role = authenticate(body.username, body.password)
    audit.record(body.username, audit.SIGN_IN if role else audit.SIGN_IN_FAILED, 200 if role else 401, audit.client_ip(request))
    if not role:
        login_limiter.failed(request)
        raise HTTPException(401, "Invalid username or password")
    return {"access_token": create_token(body.username, role), "token_type": "bearer", "role": role}


@router.get("/api/public/app", tags=["app"])
def public_app(db: Session = Depends(get_db)):
    """Only what the login screen needs."""
    s = app_settings.get(db)
    out = {"app_name": s["app_name"], "event_name": s["event_name"]}
    cfg = get_settings()
    if cfg.demo_mode:
        # The demo sign-in is public on purpose: the login screen shows it to every visitor.
        out.update(demo=True, demo_username=cfg.demo_username, demo_password=cfg.demo_password)
    return out


@router.get("/webhook", response_class=PlainTextResponse, tags=["whatsapp"])
@router.get("/api/v1/whatsapp/webhook", response_class=PlainTextResponse, include_in_schema=False)
def verify_webhook(
    mode: str = Query(None, alias="hub.mode"),
    token: str = Query(None, alias="hub.verify_token"),
    challenge: str = Query(None, alias="hub.challenge"),
):
    """Meta calls this once when the webhook URL is configured."""
    _refuse_in_demo()
    expected = get_settings().whatsapp_verify_token
    if mode == "subscribe" and token and secrets.compare_digest(token.encode(), expected.encode()):
        return challenge or ""
    raise HTTPException(403, "Verification failed")


@router.post("/webhook", tags=["whatsapp"])
@router.post("/api/v1/whatsapp/webhook", include_in_schema=False)
async def receive_webhook(request: Request):
    _refuse_in_demo()
    raw = await request.body()
    if not whatsapp.verify_signature(raw, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(401, "Bad signature")
    try:
        payload = json.loads(raw or b"{}")
    except json.JSONDecodeError:
        raise HTTPException(400, "Invalid JSON") from None
    # Acknowledge immediately; Meta retries if we take too long. Work is queued per participant, so each
    # person's messages are handled in order while different participants are processed in parallel.
    try:
        messages, statuses = whatsapp.parse_webhook(payload), whatsapp.parse_statuses(payload)
    except (AttributeError, TypeError, ValueError):
        # Acknowledge a payload we can't read: an error would make Meta re-send it again and again.
        log.warning("ignoring malformed webhook payload (%d bytes)", len(raw))  # it holds phone numbers / text
        return {"status": "ignored"}
    await run_in_threadpool(inbox.accept, messages)  # saved before we acknowledge
    for st in statuses:  # own key: delivery reports don't wait behind the participant's messages
        inbound_queue.submit(f"status:{st.recipient}", process_status, st)
    return {"status": "received"}
