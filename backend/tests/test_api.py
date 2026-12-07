"""Webhook handling, authentication and answer formatting."""

import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from app import db as dbm
from app import rag, whatsapp
from app.main import app


def text_payload(phone: str, text: str, message_id: str) -> dict:
    return {"entry": [{"changes": [{"value": {"messages": [
        {"from": phone, "id": message_id, "type": "text", "text": {"body": text}}
    ]}}]}]}


# ---------- webhook ----------

def test_webhook_verification():
    c = TestClient(app)
    ok = c.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.text == "42"
    bad = c.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "42"})
    assert bad.status_code == 403


def test_webhook_message_gets_reply_and_duplicates_are_ignored(wa):
    c = TestClient(app)
    payload = text_payload("910000000201", "hi", "wamid.1")
    assert c.post("/webhook", json=payload).status_code == 200
    first = len(wa.sent)
    assert first >= 2 and "Welcome" in wa.texts_to("910000000201")[0]
    c.post("/webhook", json=payload)  # Meta re-delivers the same message
    assert len(wa.sent) == first


def test_webhook_signature_is_checked_when_secret_set(wa, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "whatsapp_app_secret", "s3cret")
    c = TestClient(app)
    body = json.dumps(text_payload("910000000202", "hi", "wamid.2")).encode()
    assert c.post("/webhook", content=body, headers={"X-Hub-Signature-256": "sha256=bad"}).status_code == 401
    sig = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    assert c.post("/webhook", content=body, headers={"X-Hub-Signature-256": sig}).status_code == 200


def test_webhook_non_text_message_is_handled(wa):
    c = TestClient(app)
    payload = {"entry": [{"changes": [{"value": {"messages": [
        {"from": "910000000203", "id": "wamid.3", "type": "image", "image": {"id": "x"}}
    ]}}]}]}
    assert c.post("/webhook", json=payload).status_code == 200
    assert wa.texts_to("910000000203")  # still gets a reply (starts registration)


def test_template_quick_reply_is_parsed():
    payload = {"entry": [{"changes": [{"value": {"messages": [
        {"from": "91", "id": "w", "type": "button", "button": {"text": "Join a team", "payload": "team|join"}}
    ]}}]}]}
    (msg,) = whatsapp.parse_webhook(payload)
    assert msg.text == "Join a team" and msg.reply_id == "team|join" and not msg.poll_answer


# ---------- auth ----------

@pytest.mark.parametrize("path", [
    "/api/admin/users", "/api/admin/stats", "/api/admin/teams", "/api/admin/live", "/api/admin/documents",
    "/api/admin/rag/settings", "/api/admin/team/settings", "/api/admin/templates", "/api/admin/responses",
    "/api/admin/settings",
])
def test_admin_endpoints_require_auth(path):
    assert TestClient(app).get(path).status_code == 401


def test_login_rejects_wrong_password():
    r = TestClient(app).post("/api/auth/login", json={"username": "admin", "password": "nope"})
    assert r.status_code == 401


# ---------- answer formatting ----------

@pytest.mark.parametrize("text,expected", [
    ("Contact help@hack.org or call +91 98765 43210 before 9 AM.",
     "Contact *help@hack.org* or call *+91 98765 43210* before *9 AM*."),
    ("Your join code is CC-4821, registration ID REG-2024.", "Your join code is *CC-4821*, registration ID REG-2024."),
    ("See https://x.org/a-1234 and **10 Dec**", "See https://x.org/a-1234 and *10 Dec*"),
])
def test_highlighting(text, expected):
    assert rag.finalize_answer(text, 300) == expected


def test_trim_keeps_bold_balanced():
    out = rag.finalize_answer("Registration closes on *15 November 2026 at midnight* so hurry", 40)
    assert len(out) <= 40 and out.count("*") % 2 == 0


def test_users_are_paged_with_total(client):
    with dbm.SessionLocal() as s:
        s.add_all(dbm.User(phone=f"9100000{i:03d}", name=f"P{i}", registered_at=dbm.utcnow()) for i in range(7))
        s.add(dbm.User(phone="9199999999"))  # still registering: not in the "registered" list
        s.commit()
    first = client.get("/api/admin/users?limit=5").json()
    rest = client.get("/api/admin/users?limit=5&offset=5").json()
    assert (first["total"], len(first["items"]), len(rest["items"])) == (7, 5, 2)
    assert not {u["id"] for u in first["items"]} & {u["id"] for u in rest["items"]}
    found = client.get("/api/admin/users?search=P3").json()
    assert found["total"] == 1 and found["items"][0]["name"] == "P3"
    assert client.get("/api/admin/users?limit=100000").status_code == 422


def test_stats_include_trend_and_problem_counts(client):
    with dbm.SessionLocal() as s:
        s.add(dbm.User(phone="9100000777", name="Today", registered_at=dbm.utcnow()))
        s.commit()
    data = client.get("/api/admin/stats").json()
    trend = data["registrations_by_day"]
    assert len(trend) == 14 and trend[-1]["count"] == 1 and sum(d["count"] for d in trend) == 1
    assert (data["teams_with_problem"], data["problem_proposals"], data["problem_mode"]) == (0, 0, "pick")
