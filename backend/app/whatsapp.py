"""Meta WhatsApp Cloud API helpers."""

import hashlib
import hmac
import logging
import random
import threading
import time
from dataclasses import dataclass

import httpx

from .config import get_settings
from .formatting import normalize, plain

log = logging.getLogger(__name__)

# Cloud API length limits (characters).
TEXT_MAX = 4096              # text message body
INTERACTIVE_BODY_MAX = 1024  # body of a button message
LIST_BODY_MAX = 4096         # body of a list message
HEADER_MAX = 60              # interactive header and footer
BUTTON_TITLE_MAX = 20
LIST_BUTTON_MAX = 20         # the list's "open menu" button
ROW_TITLE_MAX = 24
ROW_DESCRIPTION_MAX = 72
MAX_BUTTONS = 3
MAX_ROWS = 10


@dataclass
class Inbound:
    phone: str
    message_id: str
    text: str | None  # None for non-text messages (images, audio, ...)
    poll_answer: bool = False  # True when the user tapped an option on one of our poll messages
    reply_id: str = ""  # id of the tapped button / list row
    timestamp: int = 0  # seconds since epoch, as sent by WhatsApp
    context_id: str = ""  # id of our message they swiped to reply to (WhatsApp "context"), if any


@dataclass
class Status:
    """Delivery report for a message we sent: sent | delivered | read | failed."""

    message_id: str
    status: str
    recipient: str
    error_code: int | None = None
    error_title: str = ""


def is_configured() -> bool:
    s = get_settings()
    return bool(s.whatsapp_token and s.whatsapp_phone_number_id)


def verify_signature(raw_body: bytes, header: str | None) -> bool:
    secret = get_settings().whatsapp_app_secret
    if not secret:
        return True  # signature check disabled
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


# Not something the participant "said": a reaction (👍 on one of our messages), a system notice (number
# changed), or a status-like event. Replying "please send text" to these would be noise.
IGNORED_TYPES = {"reaction", "system", "ephemeral", "request_welcome"}


def parse_webhook(payload: dict) -> list[Inbound]:
    out: list[Inbound] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            for msg in change.get("value", {}).get("messages", []) or []:
                if msg.get("type") in IGNORED_TYPES or not msg.get("from"):
                    continue
                text = None
                poll_answer = False
                reply_id = ""
                if msg.get("type") == "text":
                    text = msg.get("text", {}).get("body")
                elif msg.get("type") == "interactive":
                    inter = msg.get("interactive", {})
                    reply = inter.get("button_reply") or inter.get("list_reply") or {}
                    text = reply.get("title")
                    reply_id = str(reply.get("id", ""))
                    poll_answer = reply_id.startswith("q")
                elif msg.get("type") == "button":  # quick-reply button on a message template
                    btn = msg.get("button", {})
                    text = btn.get("text")
                    reply_id = str(btn.get("payload") or "")
                out.append(
                    Inbound(
                        phone=msg.get("from", ""),
                        message_id=msg.get("id", ""),
                        text=text,
                        poll_answer=poll_answer,
                        reply_id=reply_id,
                        timestamp=int(msg.get("timestamp") or 0),
                        context_id=str((msg.get("context") or {}).get("id") or ""),
                    )
                )
    out.sort(key=lambda m: m.timestamp)  # a batch may list messages out of order
    return out


def parse_statuses(payload: dict) -> list[Status]:
    out: list[Status] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            for st in change.get("value", {}).get("statuses", []) or []:
                err = (st.get("errors") or [{}])[0]
                code = err.get("code")
                out.append(Status(
                    message_id=st.get("id", ""),
                    status=st.get("status", ""),
                    recipient=st.get("recipient_id", ""),
                    error_code=int(code) if str(code or "").isdigit() else None,
                    error_title=(err.get("title") or err.get("message") or "")[:300],
                ))
    return out


def mask(phone: str) -> str:
    """Phone number safe for logs: +91******3210."""
    return f"{phone[:2]}{'*' * max(0, len(phone) - 6)}{phone[-4:]}" if len(phone) > 6 else "***"


def display_text(msg: dict) -> str:
    """A message's visible text in one string (header, body, footer), for the Test Bot and message log."""
    return "\n\n".join(p for p in (msg.get("header"), msg.get("text"), msg.get("footer")) if p)


def clip_unique(titles: list[str], limit: int) -> list[str]:
    """Titles cut to WhatsApp's limit and kept distinct: Meta rejects a message whose buttons / rows share a title,
    which happens when two options only differ after the cut. Duplicates end in " 2", " 3", ..."""
    out: list[str] = []
    for t in titles:
        clipped, n = t[:limit], 2
        while clipped in out:
            suffix = f" {n}"
            clipped, n = t[: limit - len(suffix)].rstrip() + suffix, n + 1
        out.append(clipped)
    return out


def _interactive(msg: dict) -> dict:
    """Cloud API payload for a {"type": "buttons" | "list", ...} message (WhatsApp's length limits applied).
    Optional "header" (bold line above the body) and "footer" (small grey line below it), HEADER_MAX chars each.
    Only the body renders formatting: header, footer, buttons and rows are sent without markers."""
    extra = {}
    if msg.get("header"):
        extra["header"] = {"type": "text", "text": plain(msg["header"])[:HEADER_MAX]}
    if msg.get("footer"):
        extra["footer"] = {"text": plain(msg["footer"])[:HEADER_MAX]}
    body = normalize(msg["text"])
    if msg["type"] == "buttons":
        buttons = msg["buttons"][:MAX_BUTTONS]
        titles = clip_unique([plain(b["title"]) for b in buttons], BUTTON_TITLE_MAX)
        return {
            "type": "button",
            **extra,
            "body": {"text": body[:INTERACTIVE_BODY_MAX]},
            "action": {"buttons": [{"type": "reply", "reply": {"id": b["id"], "title": t}} for b, t in zip(buttons, titles, strict=False)]},
        }
    rows_in = msg["rows"][:MAX_ROWS]
    rows = [
        {"id": r["id"], "title": t,
         **({"description": plain(r["description"])[:ROW_DESCRIPTION_MAX]} if r.get("description") else {})}
        for r, t in zip(rows_in, clip_unique([plain(r["title"]) for r in rows_in], ROW_TITLE_MAX), strict=False)
    ]
    return {
        "type": "list",
        **extra,
        "body": {"text": body[:LIST_BODY_MAX]},
        "action": {"button": plain(msg.get("button", "Choose"))[:LIST_BUTTON_MAX], "sections": [{"title": "Options", "rows": rows}]},
    }


# ---------- sending ----------
# Every send returns the WhatsApp message id (truthy) when Meta accepted the message, or None.
# "Accepted" is not "delivered": delivery and failures arrive later as status webhooks (parse_statuses).

REENGAGEMENT_ERROR = 131047  # more than 24 hours since the participant's last message
# Temporary errors worth retrying: app / account rate limits, throughput, pair rate limit, Meta outages.
RETRYABLE_ERRORS = {1, 2, 4, 17, 80007, 130429, 131000, 131016, 131056, 133004}
PAIR_RATE_LIMIT = 131056  # too many messages to the same number in a short time
_sleep = time.sleep  # patched in tests

_client: httpx.Client | None = None
_client_lock = threading.Lock()


def _http() -> httpx.Client:
    """One pooled HTTP/1.1 keep-alive client per process: no new TLS handshake for every message."""
    global _client
    with _client_lock:
        if _client is None:
            _client = httpx.Client(
                timeout=httpx.Timeout(15.0, connect=5.0),
                limits=httpx.Limits(max_connections=64, max_keepalive_connections=32, keepalive_expiry=60),
            )
    return _client


class RateLimiter:
    """Token bucket shared by all threads, keeping us under the Cloud API's messages-per-second limit."""

    def __init__(self, per_second: float, burst: float | None = None):
        self.rate = max(per_second, 0.1)
        self.capacity = burst or max(1.0, self.rate)
        self.tokens = self.capacity
        self.updated = time.monotonic()
        self.lock = threading.Lock()

    def acquire(self) -> None:
        while True:
            with self.lock:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
                self.updated = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return
                wait = (1 - self.tokens) / self.rate
            _sleep(wait)


_limiter: RateLimiter | None = None
_bulk_limiter: RateLimiter | None = None


def _rate_limiter() -> RateLimiter:
    global _limiter
    with _client_lock:  # created once: two limiters would allow twice the rate
        if _limiter is None:
            _limiter = RateLimiter(get_settings().whatsapp_max_per_second)
    return _limiter


def _broadcast_limiter() -> RateLimiter:
    """Broadcasts (go-live, question sets) get only part of the send rate, so replies to people
    chatting with the bot never queue behind hundreds of broadcast messages."""
    global _bulk_limiter
    with _client_lock:
        if _bulk_limiter is None:
            s = get_settings()
            _bulk_limiter = RateLimiter(s.whatsapp_max_per_second * s.whatsapp_broadcast_share)
    return _bulk_limiter


def _error_code(resp: httpx.Response) -> int | None:
    try:
        return int(resp.json()["error"]["code"])
    except Exception:  # noqa: BLE001
        return None


def _backoff(attempt: int, code: int | None, resp: httpx.Response | None) -> float:
    if resp is not None and (ra := resp.headers.get("Retry-After", "")).isdigit():
        return min(float(ra), 30.0)
    if code == PAIR_RATE_LIMIT:
        return 6.0 + random.random()  # WhatsApp allows about one message per 6 s to the same number
    return min(8.0, 0.5 * 2**attempt) + random.random() * 0.5


def send_message(to: str, msg: dict, bulk: bool = False) -> str | None:
    """Send one message dict: {"type": "text" | "buttons" | "list", "text": ..., ...}. Message id if accepted.
    bulk=True for broadcasts: they yield to conversation replies (see _broadcast_limiter)."""
    if msg["type"] == "text":
        return send_text(to, msg["text"], bulk)
    return _post(to, {"type": "interactive", "interactive": _interactive(msg)}, bulk)


def send_text(to: str, body: str, bulk: bool = False) -> str | None:
    return _post(to, {"type": "text", "text": {"preview_url": False, "body": normalize(body)[:TEXT_MAX]}}, bulk)


def show_typing(message_id: str) -> None:
    """Mark their message as read (blue ticks) and show "typing…" until our reply arrives (max 25 s).
    Used before slow answers (the LLM), so a few seconds of thinking doesn't look like a dead bot.
    Best effort: no retries, failures only logged."""
    s = get_settings()
    if not is_configured() or not message_id:
        return
    _rate_limiter().acquire()
    try:
        resp = _http().post(
            f"https://graph.facebook.com/{s.whatsapp_api_version}/{s.whatsapp_phone_number_id}/messages",
            headers={"Authorization": f"Bearer {s.whatsapp_token}"},
            json={"messaging_product": "whatsapp", "status": "read", "message_id": message_id,
                  "typing_indicator": {"type": "text"}},
            timeout=5.0,
        )
        if resp.status_code >= 400:
            log.info("typing indicator not shown (%s)", resp.status_code)
    except httpx.HTTPError as exc:
        log.info("typing indicator not shown: %s", exc.__class__.__name__)


def send_template(to: str, name: str, lang: str) -> str | None:
    """Send an approved message template (allowed outside the 24-hour customer service window)."""
    return _post(to, {"type": "template", "template": {"name": name, "language": {"code": lang}}})


def _post(to: str, message: dict, bulk: bool = False) -> str | None:
    s = get_settings()
    if not is_configured():
        log.warning("WhatsApp not configured; not sending a %s message to %s", message.get("type"), mask(to))
        return None
    url = f"https://graph.facebook.com/{s.whatsapp_api_version}/{s.whatsapp_phone_number_id}/messages"
    body = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, **message}
    retries = max(0, s.whatsapp_send_retries)
    for attempt in range(retries + 1):
        if bulk:
            _broadcast_limiter().acquire()
        _rate_limiter().acquire()
        try:
            resp = _http().post(url, headers={"Authorization": f"Bearer {s.whatsapp_token}"}, json=body)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            # The request never reached Meta, so retrying can't send it twice.
            if attempt < retries:
                _sleep(_backoff(attempt, None, None))
                continue
            log.error("WhatsApp send to %s failed: %s", mask(to), exc.__class__.__name__)
            return None
        except httpx.HTTPError as exc:
            # e.g. a read timeout: Meta may have accepted it, so don't risk a duplicate message.
            log.error("WhatsApp send to %s failed: %s", mask(to), exc.__class__.__name__)
            return None
        if resp.status_code < 400:
            try:
                return str(resp.json()["messages"][0]["id"])
            except Exception:  # noqa: BLE001
                return "accepted"
        code = _error_code(resp)
        if (resp.status_code == 429 or resp.status_code >= 500 or code in RETRYABLE_ERRORS) and attempt < retries:
            log.warning("WhatsApp send to %s rate limited / temporary error (%s, code %s); retrying",
                        mask(to), resp.status_code, code)
            _sleep(_backoff(attempt, code, resp))
            continue
        log.error("WhatsApp send to %s failed (%s): %s", mask(to), resp.status_code, resp.text[:300])
        return None
    return None
