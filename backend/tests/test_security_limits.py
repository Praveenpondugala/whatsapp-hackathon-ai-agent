"""Phase 0 hardening: join-code guessing, team privacy, LLM question limits and what goes to LLM providers."""

import pytest

from app import llm, teams
from app.config import get_settings
from app.db import SessionLocal


@pytest.fixture
def leader(chat):
    a = chat("910000000201")
    a.register("Priya Shah", "priya@example.com", "S1023")
    return a


@pytest.fixture
def joiner(chat):
    b = chat("910000000202")
    b.register("Rahul Kumar", "rahul@example.com", "S1044")
    return b


def go_live(client):
    assert client.post("/api/admin/live", json={}).status_code == 200


def code_of(client, name):
    return next(t["join_code"] for t in client.get("/api/admin/teams").json() if t["name"] == name)


# ---------- join codes ----------

def test_new_join_codes_have_six_digits_and_old_four_digit_codes_still_work():
    assert teams.normalize_code("cc 123456") == "CC-123456"
    assert teams.normalize_code("CC-4821") == "CC-4821"  # teams created before this change
    assert teams.normalize_code("CC-12345") is None
    with SessionLocal() as db:
        assert teams.CODE_RE.match(teams.new_join_code(db, "Code Crushers")).group(2).__len__() == 6


def test_guessing_join_codes_is_paused_after_repeated_misses(client, leader, joiner, monkeypatch):
    monkeypatch.setattr(get_settings(), "join_failures_per_window", 3)
    go_live(client)
    leader.say("Create new team", "team|create")
    leader.say("Code Crushers")
    real = code_of(client, "Code Crushers")

    joiner.say("Join a team", "team|join")
    for guess in ("ZZ-100000", "ZZ-100001", "ZZ-100002"):
        joiner.say(guess)
        assert "couldn't find a team" in joiner.text()
    joiner.say(real)  # even the right code is refused while paused
    assert "joining is paused" in joiner.text()
    assert all(not m for t in client.get("/api/admin/teams").json() for m in t["members"])


def test_full_or_locked_team_is_not_counted_as_a_guess(client, leader, joiner, monkeypatch):
    monkeypatch.setattr(get_settings(), "join_failures_per_window", 1)
    client.put("/api/admin/team/settings", json={"team_min_members": 1, "team_max_members": 1})
    go_live(client)
    leader.say("Create new team", "team|create")
    leader.say("Code Crushers")
    real = code_of(client, "Code Crushers")
    joiner.say("Join a team", "team|join")
    joiner.say(real)
    assert "already full" in joiner.text()
    joiner.say(real)
    assert "already full" in joiner.text()  # a real code: not paused


def test_my_team_shows_names_but_not_emails_or_student_ids(client, leader, joiner):
    go_live(client)
    leader.say("Create new team", "team|create")
    leader.say("Code Crushers")
    joiner.say("Join a team", "team|join")
    joiner.say(code_of(client, "Code Crushers"))
    joiner.say("my team")
    text = joiner.text()
    assert "Priya Shah" in text and "Rahul Kumar" in text
    assert "priya@example.com" not in text and "S1023" not in text and "rahul@example.com" not in text


# ---------- LLM questions ----------

def test_question_limit_stops_llm_calls(chat, monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "chat_json", lambda messages: calls.append(messages) or llm.LLMResult({"reply": "Hall A."}, "anthropic"))
    monkeypatch.setattr(get_settings(), "llm_questions_per_window", 2)
    p = chat("910000000203")
    for _ in range(2):
        p.say("When does it start?")
        assert "Hall A." in p.text()
    p.say("When does it start?")
    assert "asked a lot of questions" in p.text()
    assert len(calls) == 2


def test_registration_details_are_not_sent_to_the_llm(chat, monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "chat_json", lambda messages: seen.append(messages) or llm.LLMResult({"reply": "Hall A."}, "anthropic"))
    p = chat("910000000204")
    p.register("Priya Shah", "priya@example.com", "S1023")
    p.say("When does it start?")
    p.say("And where is lunch?")
    sent = "\n".join(m["content"] for m in seen[-1])
    assert "priya@example.com" not in sent and "S1023" not in sent and "Priya Shah" not in sent
    turns = [m for m in seen[-1] if m["role"] != "system"]
    assert [m["role"] for m in turns] == ["user", "assistant", "user"]  # the earlier Q&A, then the new question
    assert turns[-1]["content"] == "And where is lunch?"


# ---------- webhook / request hardening ----------

def test_webhook_verification_and_request_id(client):
    ok = client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.text == "42"
    assert client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "1"}).status_code == 403
    assert client.get("/health", headers={"X-Request-ID": "abc-123"}).headers["X-Request-ID"] == "abc-123"
    rid = client.get("/health", headers={"X-Request-ID": "bad id\r\nx" + "y" * 100}).headers["X-Request-ID"]
    assert rid != "" and " " not in rid and len(rid) <= 64
