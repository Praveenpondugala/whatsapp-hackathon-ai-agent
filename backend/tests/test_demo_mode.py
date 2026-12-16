"""Public demo mode: a read-only sign-in that can browse everything and use the Test Bot and playground."""

import pytest
from fastapi.testclient import TestClient

from app.auth import demo_limiter
from app.config import Settings, get_settings
from app.main import app


def text_payload(phone: str, text: str, message_id: str) -> dict:
    return {"entry": [{"changes": [{"value": {"messages": [
        {"from": phone, "id": message_id, "type": "text", "text": {"body": text}}
    ]}}]}]}


@pytest.fixture(autouse=True)
def reset_demo_limiter():
    demo_limiter.reset()


@pytest.fixture
def demo(monkeypatch):
    """Demo mode on, like a public deployment."""
    s = get_settings()
    monkeypatch.setattr(s, "demo_mode", True)
    monkeypatch.setattr(s, "demo_password", "try-the-demo")
    return s


def demo_client() -> TestClient:
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": "demo", "password": "try-the-demo"})
    assert r.status_code == 200, r.text
    assert r.json()["role"] == "demo"
    c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    return c


def test_demo_sign_in_does_not_exist_unless_demo_mode_is_on(client):
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"username": "demo", "password": "try-the-demo"}).status_code == 401
    assert "demo_username" not in c.get("/api/public/app").json()


def test_login_screen_info_offers_the_demo_sign_in(demo):
    info = TestClient(app).get("/api/public/app").json()
    assert info["demo"] is True and info["demo_username"] == "demo" and info["demo_password"] == "try-the-demo"
    assert TestClient(app).post("/api/auth/login", json={"username": "demo", "password": "wrong-password"}).status_code == 401


def test_demo_reads_pages_but_not_accounts_audit_or_exports(demo, client):
    client.post("/api/admin/teams", json={"name": "Alpha"})
    d = demo_client()
    for path in ("/api/admin/teams", "/api/admin/users", "/api/admin/stats", "/api/admin/documents"):
        assert d.get(path).status_code == 200, path
    for path in ("/api/admin/accounts", "/api/admin/audit", "/api/admin/users/export"):
        assert d.get(path).status_code == 403, path


def test_demo_cannot_change_anything(demo, client):
    team = client.post("/api/admin/teams", json={"name": "Alpha"}).json()
    d = demo_client()
    attempts = [
        ("post", "/api/admin/teams", {"name": "Hack"}),
        ("patch", f"/api/admin/teams/{team['id']}", {"name": "Renamed"}),
        ("delete", f"/api/admin/teams/{team['id']}", None),
        ("patch", "/api/admin/settings", {"app_name": "Defaced"}),
        ("post", "/api/admin/live", {}),
        ("post", "/api/admin/announcements", {"text": "spam"}),
        ("post", "/api/admin/accounts", {"username": "x", "password": "long-password-123", "role": "admin"}),
        ("put", f"/api/admin/teams/{team['id']}/feedback", {"feedback": "x", "score": 1}),
        ("delete", "/api/admin/responses", None),
        ("delete", "/api/admin/documents/1", None),
    ]
    for method, path, body in attempts:
        r = getattr(d, method)(path, **({"json": body} if body is not None else {}))
        assert r.status_code == 403, (method, path, r.status_code)
    assert client.get("/api/admin/settings").json()["app_name"] != "Defaced"
    assert "Alpha" in client.get("/api/admin/teams").text and "Renamed" not in client.get("/api/admin/teams").text


def test_demo_can_chat_with_the_test_bot(demo):
    r = demo_client().post("/api/admin/simulate", json={"phone": "910000009001", "text": "hi"})
    assert r.status_code == 200 and r.json()["messages"]


def test_demo_token_stops_working_when_demo_mode_turns_off(demo):
    d = demo_client()
    assert d.get("/api/admin/teams").status_code == 200
    demo.demo_mode = False
    assert d.get("/api/admin/teams").status_code == 401


def test_demo_chat_is_limited_per_visitor_but_reading_is_not(demo):
    demo.demo_actions_per_window = 3
    d = demo_client()
    codes = [d.post("/api/admin/simulate", json={"phone": "910000009002", "text": "hi"}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    assert d.get("/api/admin/teams").status_code == 200


def test_demo_refuses_new_test_numbers_when_full(demo):
    demo.demo_max_participants = 1
    d = demo_client()
    assert d.post("/api/admin/simulate", json={"phone": "910000009003", "text": "hi"}).status_code == 200
    assert d.post("/api/admin/simulate", json={"phone": "910000009004", "text": "hi"}).status_code == 429
    assert d.post("/api/admin/simulate", json={"phone": "910000009003", "text": "hello"}).status_code == 200


def test_demo_without_whatsapp_switches_the_webhook_off(demo, monkeypatch):
    monkeypatch.setattr(demo, "whatsapp_token", "")
    monkeypatch.setattr(demo, "whatsapp_phone_number_id", "")
    c = TestClient(app)
    assert c.post("/webhook", json=text_payload("910000000301", "hi", "wamid.demo1")).status_code == 404
    assert c.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "1"}).status_code == 404


def test_demo_with_whatsapp_configured_keeps_the_webhook(demo, wa):
    assert TestClient(app).post("/webhook", json=text_payload("910000000302", "hi", "wamid.demo2")).status_code == 200


def test_demo_without_whatsapp_needs_no_app_secret_but_with_whatsapp_it_does(monkeypatch):
    # The test environment sets WhatsApp credentials; start from a deployment that has none.
    for name in ("WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_APP_SECRET"):
        monkeypatch.delenv(name, raising=False)
    base = dict(app_env="production", jwt_secret="j" * 40, admin_password="a-strong-password", demo_mode=True, _env_file=None)
    assert Settings(**base).security_problems() == []
    monkeypatch.setenv("WHATSAPP_TOKEN", "t")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "1")
    assert any("WHATSAPP_APP_SECRET" in p for p in Settings(**base).security_problems())
    assert any("WHATSAPP_APP_SECRET" in p for p in Settings(**{**base, "demo_mode": False}).security_problems())
