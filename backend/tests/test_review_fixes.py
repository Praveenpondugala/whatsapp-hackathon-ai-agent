"""Regressions for issues found in code review."""

import copy

import httpx
import pytest
from fastapi.testclient import TestClient

from app import registration, whatsapp
from app.config import Settings
from app.main import app


def test_test_bot_never_sends_real_whatsapp_messages(client, chat, wa):
    a = chat("910000000301")
    a.register("Priya Shah", "priya@example.com", "S1023")
    r = client.post("/api/admin/broadcast", json={"set_id": "s1", "title": "Survey", "questions": [
        {"id": "q1", "type": "poll", "text": "Pizza?", "options": ["Yes", "No"]},
        {"id": "q2", "type": "poll", "text": "Coffee?", "options": ["Yes", "No"]},
    ]})
    assert r.json()["sent"] == 1
    sent_before = len(wa.sent)
    a.say("Yes", "q|s1|q1|0")  # answer through the Test Bot: the next question must not go to WhatsApp
    assert len(wa.sent) == sent_before
    assert client.get("/api/admin/responses").json()[0]["answer"] == "Yes"


def test_poll_tap_from_unknown_phone_is_ignored(client):
    r = client.post("/api/admin/simulate", json={"phone": "910000000399", "text": "Yes", "reply_id": "q|x|y|0"})
    assert r.status_code == 200 and r.json()["user"] is None


def test_team_name_is_not_swallowed_by_pending_text_question(client, chat):
    a = chat("910000000302")
    a.register("Priya Shah", "priya@example.com", "S1023")
    client.post("/api/admin/broadcast", json={"set_id": "s2", "questions": [{"id": "q1", "type": "text", "text": "Your role?"}]})
    client.post("/api/admin/live", json={})
    a.say("Create new team", "team|create")
    a.say("Code Crushers")
    assert "Team *Code Crushers* created" in a.text()


def test_editing_template_mid_registration_restarts_instead_of_crashing(client, chat):
    a = chat("910000000303")
    a.say("hi")
    a.say("Priya Shah")  # now waiting for the email
    tpl = client.get("/api/admin/templates").json()[0]
    cfg = copy.deepcopy(tpl["config"])
    cfg["questions"] = [q for q in cfg["questions"] if q["id"] != "email"]
    assert client.put(f"/api/admin/templates/{tpl['id']}", json={"name": tpl["name"], "config": cfg}).status_code == 200
    a.say("priya@example.com")
    assert "Welcome" in a.text()  # started over with the new questions


def test_back_past_teammate_count_does_not_crash(client, chat):
    cfg = registration.normalize_config(None)
    cfg["questions"] = [q for q in cfg["questions"] if q["id"] == "name"]
    cfg["team"].update(enabled=True, min_members=1, max_members=3,
                       member_questions=[{"id": "name", "title": "Name", "label": "Teammate {n} name?", "field": "name", "type": "text"}])
    tpl = client.post("/api/admin/templates", json={"name": "Teams", "config": cfg}).json()
    client.post(f"/api/admin/templates/{tpl['id']}/activate")
    a = chat("910000000304")
    a.say("hi")
    a.say("Priya Shah")
    a.say("Code Crushers")
    a.say("3")
    a.say("Rahul Kumar")  # teammate 1
    a.say("back")
    a.say("back")  # back to the count question
    a.say("1")
    a.say("Asha Rao")
    assert "Is everything correct?" in a.text()


def test_overlong_student_id_is_rejected_politely(chat):
    a = chat("910000000305")
    a.say("hi")
    a.say("Priya Shah")
    a.say("priya@example.com")
    a.say("S" * 80)
    assert "too long" in a.text()


def test_login_is_rate_limited():
    c = TestClient(app)
    codes = [c.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429


def test_login_with_non_ascii_password_is_a_clean_401():
    assert TestClient(app).post("/api/auth/login", json={"username": "admin", "password": "pässwörd"}).status_code == 401


def test_csv_export_neutralises_formulas(client, chat):
    a = chat("910000000306")
    a.register("Priya Shah", "priya@example.com", "S1023")
    client.patch(f"/api/admin/users/{a.say('hi') and client.get('/api/admin/users').json()['items'][0]['id']}", json={"student_id": "=1+2"})
    assert "'=1+2" in client.get("/api/admin/users/export").text


def test_admin_rename_rejects_duplicate_team_names(client):
    client.post("/api/admin/teams", json={"name": "Code Crafters"})
    other = client.post("/api/admin/teams", json={"name": "Night Owls"}).json()
    assert client.patch(f"/api/admin/teams/{other['id']}", json={"name": "code-crafters"}).status_code == 409


def test_whatsapp_network_error_is_reported_not_raised(monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectTimeout("timeout")

    monkeypatch.setattr(whatsapp._http(), "post", boom)
    monkeypatch.setattr(whatsapp, "_sleep", lambda s: None)
    assert whatsapp.send_text("910000000307", "hi") is None


def test_production_refuses_insecure_defaults():
    s = Settings(_env_file=None, app_env="production", admin_password="admin123", jwt_secret="change-me")
    problems = s.security_problems()
    assert len(problems) == 3 and s.is_production


def test_app_settings_are_shared_and_validated(client):
    r = client.patch("/api/admin/settings", json={"app_name": "HackBot", "whatsapp_number": "+91 98765-43210", "qr_message": "Hi!"})
    assert r.status_code == 200 and r.json()["whatsapp_number"] == "+919876543210"
    assert TestClient(app).get("/api/public/app").json() == {"app_name": "HackBot", "event_name": "Test Hackathon"}
    assert client.patch("/api/admin/settings", json={"whatsapp_number": "123"}).status_code == 422


def test_event_name_is_set_in_the_dashboard(client, chat):
    assert client.get("/api/admin/settings").json()["event_name"] == "Test Hackathon"  # .env until changed
    r = client.patch("/api/admin/settings", json={"event_name": "City Hackathon 2026"})
    assert r.status_code == 200 and r.json()["event_name"] == "City Hackathon 2026"
    assert client.patch("/api/admin/settings", json={"event_name": ""}).status_code == 422
    p = chat("910000000901")
    p.say("hi")
    assert "City Hackathon 2026" in p.text() and "Test Hackathon" not in p.text()
    assert client.get("/api/admin/live").json()["event_name"] == "City Hackathon 2026"


@pytest.mark.parametrize("phone", ["abc", "91 98"])
def test_simulate_rejects_invalid_phone(client, phone):
    assert client.post("/api/admin/simulate", json={"phone": phone, "text": "hi"}).status_code == 422


def test_upload_rejects_too_many_files(client):
    files = [("files", (f"f{i}.txt", b"hello", "text/plain")) for i in range(11)]
    assert client.post("/api/admin/documents", files=files).status_code == 400
