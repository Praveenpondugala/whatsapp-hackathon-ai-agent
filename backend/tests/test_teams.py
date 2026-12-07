"""Phase 2: going live, creating and joining teams with join codes, team commands."""

from datetime import timedelta

import pytest


@pytest.fixture
def leader(chat):
    a = chat("910000000101")
    a.register("Priya Shah", "priya@example.com", "S1023")
    return a


def go_live(client, **body):
    r = client.post("/api/admin/live", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def create_team(client, user, name="Code Crushers") -> str:
    user.say("Create new team", "team|create")
    user.say(name)
    return next(t["join_code"] for t in client.get("/api/admin/teams").json() if t["name"] == name)


def test_team_buttons_do_nothing_before_going_live(leader):
    leader.say("", "team|create")
    assert "opens when the hackathon goes live" in leader.text()


def test_go_live_pushes_buttons_to_registered_without_team(client, leader, wa):
    result = go_live(client)
    assert result["live"] is True
    push = result["push"]  # a finished broadcast job (tests run jobs inline)
    assert push["status"] == "done" and push["kind"] == "go_live" and push["done"] == 1
    assert {k: push[k] for k in ("total", "sent", "via_template", "failed", "failed_names", "outside_window", "outside_window_names")} == {
        "total": 1, "sent": 1, "via_template": 0, "failed": 0, "failed_names": [], "outside_window": 0, "outside_window_names": []}
    to, msg = wa.sent[-1]
    assert to == leader.phone and msg["type"] == "interactive"
    assert [b["reply"]["title"] for b in msg["interactive"]["action"]["buttons"]] == ["Create new team", "Join a team"]


def test_go_live_uses_template_outside_24h_window(client, leader, wa, monkeypatch):
    from sqlalchemy import update

    from app.config import get_settings
    from app.db import Message, SessionLocal, utcnow

    monkeypatch.setattr(get_settings(), "whatsapp_reengagement_template_name", "hackathon_live")
    with SessionLocal() as db:  # their last message was two days ago: the 24-hour window is closed
        db.execute(update(Message).values(created_at=utcnow() - timedelta(days=2)))
        db.commit()
    push = go_live(client)["push"]
    assert push["sent"] == 0 and push["via_template"] == 1
    assert wa.sent[-1][1]["type"] == "template"


def test_go_live_reports_failures_without_template(client, leader, wa):
    wa.unreachable.add(leader.phone)
    push = go_live(client)["push"]
    assert push["failed"] == 1 and push["failed_names"] == ["Priya Shah"]


def test_create_and_join_team(client, chat, leader):
    go_live(client)
    leader.say("ok")
    assert any(m["buttons"] for m in leader.mine())  # pending choice is shown again
    code = create_team(client, leader)
    assert f"*{code}*" in leader.text()

    b = chat("910000000102")
    b.register("Rahul Kumar", "rahul@example.com", "S1044")
    assert any(m["buttons"] for m in b.mine())  # registered after go-live: buttons straight away
    b.tap("Join")
    b.say(code.lower().replace("-", ""))  # codes are case/dash insensitive
    assert "You've joined *Code Crushers*" in b.text()
    note = next(m for m in b.last if m["to"] == leader.phone)
    assert "*Rahul Kumar*" in note["text"]

    team = client.get("/api/admin/teams").json()[0]
    assert team["leader"]["name"] == "Priya Shah" and team["size"] == 2
    assert [m["name"] for m in team["members"]] == ["Rahul Kumar"]


def test_my_team_highlights_members(client, chat, leader):
    go_live(client)
    code = create_team(client, leader)
    b = chat("910000000103")
    b.register("Rahul Kumar", "rahul@example.com", "S1044")
    b.tap("Join")
    b.say(code)
    b.say("my team")
    text = b.text()
    assert "*Priya Shah*" in text and "*Rahul Kumar*" in text and "👑 Leader" in text and f"*{code}*" in text


def test_duplicate_team_name_is_rejected_case_insensitively(client, chat, leader):
    go_live(client)
    create_team(client, leader)
    b = chat("910000000104")
    b.register("Rahul Kumar", "rahul@example.com", "S1044")
    b.tap("Create")
    b.say("code crushers")
    assert "already exists" in b.text()


def test_wrong_and_malformed_join_codes(client, chat, leader):
    go_live(client)
    b = chat("910000000105")
    b.register("Rahul Kumar", "rahul@example.com", "S1044")
    b.tap("Join")
    b.say("ZZ-0000")
    assert "couldn't find a team" in b.text()
    b.say("hello")
    assert "doesn't look like a join code" in b.text()


def test_full_team_cannot_be_joined(client, chat, leader):
    client.put("/api/admin/team/settings", json={"team_min_members": 1, "team_max_members": 1})
    go_live(client)
    code = create_team(client, leader)
    b = chat("910000000106")
    b.register("Rahul Kumar", "rahul@example.com", "S1044")
    b.tap("Join")
    b.say(code)
    assert "already full" in b.text()


def test_leader_leaving_hands_over_and_last_member_leaving_deletes_team(client, chat, leader):
    go_live(client)
    code = create_team(client, leader)
    b = chat("910000000107")
    b.register("Rahul Kumar", "rahul@example.com", "S1044")
    b.tap("Join")
    b.say(code)

    leader.say("leave team")
    assert "You've left" in leader.text()
    assert any("now the *team leader*" in m["text"] for m in leader.last if m["to"] == b.phone)
    assert client.get("/api/admin/teams").json()[0]["leader"]["name"] == "Rahul Kumar"

    b.say("leave team")
    assert client.get("/api/admin/teams").json() == []


def test_closing_team_formation(client, leader):
    go_live(client)
    assert client.delete("/api/admin/live").json()["live"] is False
    leader.say("", "team|join")
    assert "opens when the hackathon goes live" in leader.text()


def test_team_size_validation(client):
    r = client.put("/api/admin/team/settings", json={"team_min_members": 5, "team_max_members": 2})
    assert r.status_code == 422


def test_deleting_leader_hands_over_team(client, chat, leader):
    go_live(client)
    code = create_team(client, leader)
    b = chat("910000000108")
    b.register("Rahul Kumar", "rahul@example.com", "S1044")
    b.tap("Join")
    b.say(code)
    users = {u["name"]: u["id"] for u in client.get("/api/admin/users?status=all").json()["items"]}
    assert client.delete(f"/api/admin/users/{users['Priya Shah']}").status_code == 204
    assert client.get("/api/admin/teams").json()[0]["leader"]["name"] == "Rahul Kumar"


def test_admin_removes_whatsapp_member_from_team(client, chat, leader):
    go_live(client)
    code = create_team(client, leader)
    b = chat("910000000109")
    b.register("Rahul Kumar", "rahul@example.com", "S1044")
    b.tap("Join")
    b.say(code)
    team = client.get("/api/admin/teams").json()[0]
    rahul = team["members"][0]
    assert rahul["kind"] == "user"

    # wrong team id is rejected
    assert client.delete(f"/api/admin/teams/{team['id'] + 99}/users/{rahul['id']}").status_code == 404

    assert client.delete(f"/api/admin/teams/{team['id']}/users/{rahul['id']}").status_code == 204
    team = client.get("/api/admin/teams").json()[0]
    assert team["members"] == [] and team["leader"]["name"] == "Priya Shah"
    # still registered, free to join again
    users = {u["name"]: u for u in client.get("/api/admin/users?status=all").json()["items"]}
    assert "Rahul Kumar" in users
    b.say("", "team|join")
    b.say(code)
    assert "You've joined" in b.text()


def test_locked_team_cannot_be_joined_or_left(client, chat, leader):
    go_live(client)
    code = create_team(client, leader)
    team = client.get("/api/admin/teams").json()[0]
    assert team["locked"] is False
    assert client.put(f"/api/admin/teams/{team['id']}/lock", json={"locked": True}).json()["locked"] is True
    assert client.get("/api/admin/teams").json()[0]["locked"] is True

    b = chat("910000000110")
    b.register("Rahul Kumar", "rahul@example.com", "S1044")
    b.tap("Join")
    b.say(code)
    assert "locked by the organisers" in b.text()

    leader.say("leave team")
    assert "can't leave" in leader.text()
    leader.say("my team")
    assert "Locked" in leader.text()

    client.put(f"/api/admin/teams/{team['id']}/lock", json={"locked": False})
    b.say("", "team|join")
    b.say(code)
    assert "You've joined" in b.text()


def test_lock_unknown_team_is_404(client):
    assert client.put("/api/admin/teams/999/lock", json={"locked": True}).status_code == 404


def test_lock_all_teams_only_admins_can_change_teams(client, chat, leader):
    go_live(client)
    code = create_team(client, leader)
    b = chat("910000000111")
    b.register("Rahul Kumar", "rahul@example.com", "S1044")
    b.say("", "team|create")  # mid-way through creating a team when the lock lands

    assert client.put("/api/admin/teams/lock", json={"locked": True}).json() == {"locked": True}
    assert client.get("/api/admin/teams/lock").json() == {"locked": True}
    client.post("/api/admin/teams", json={"name": "Byte Club"})  # admins can still change teams
    assert all(t["locked"] for t in client.get("/api/admin/teams").json())

    b.say("Rahul's Team")
    assert "Teams are locked" in b.text()
    b.say("", "team|join")
    assert "Teams are locked" in b.text()
    leader.say("leave team")
    assert "can't leave" in leader.text()
    leader.say("", "team|join")
    assert "leave team" not in leader.text() and "locked" in leader.text()
    assert client.post("/api/admin/live/remind").status_code == 400

    client.put("/api/admin/teams/lock", json={"locked": False})
    assert not any(t["locked"] for t in client.get("/api/admin/teams").json())
    b.say("", "team|join")
    b.say(code)
    assert "You've joined" in b.text()
    leader.say("leave team")
    assert "You've left" in leader.text()
