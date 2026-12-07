"""Dashboard accounts, judge permissions and the audit log."""

from fastapi.testclient import TestClient

from app.main import app

JUDGE_PW = "judge-password-123"


def sign_in(username: str, password: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    return c


def add_judge(client) -> int:
    r = client.post("/api/admin/accounts", json={"username": "judy", "password": JUDGE_PW, "role": "judge"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_judge_can_only_read_teams_and_write_feedback(client):
    add_judge(client)
    team = client.post("/api/admin/teams", json={"name": "Alpha"}).json()
    judge = sign_in("judy", JUDGE_PW)
    assert judge.get("/api/admin/teams").status_code == 200
    assert judge.get("/api/admin/teams/lock").status_code == 200
    assert judge.put(f"/api/admin/teams/{team['id']}/feedback", json={"feedback": "Great demo", "score": 90}).status_code == 200
    for method, path in [("get", "/api/admin/users"), ("delete", f"/api/admin/teams/{team['id']}"),
                         ("get", "/api/admin/accounts"), ("post", "/api/admin/live")]:
        assert getattr(judge, method)(path).status_code == 403, path


def test_removed_account_loses_access_and_bad_logins_fail(client):
    judge_id = add_judge(client)
    judge = sign_in("judy", JUDGE_PW)
    assert client.post("/api/auth/login", json={"username": "judy", "password": "wrong-password-1"}).status_code == 401
    assert client.post("/api/admin/accounts", json={"username": "admin", "password": JUDGE_PW, "role": "admin"}).status_code == 409
    assert client.post("/api/admin/accounts", json={"username": "judy", "password": JUDGE_PW, "role": "admin"}).status_code == 409
    assert client.delete(f"/api/admin/accounts/{judge_id}").status_code == 204
    assert judge.get("/api/admin/teams").status_code == 401


def test_audit_log_records_changes_and_sign_ins(client):
    add_judge(client)
    team = client.post("/api/admin/teams", json={"name": "Alpha"}).json()
    judge = sign_in("judy", JUDGE_PW)
    judge.put(f"/api/admin/teams/{team['id']}/feedback", json={"feedback": "Nice", "score": 70})
    judge.get("/api/admin/users")  # refused: not a change, not logged
    client.post("/api/admin/simulate", json={"phone": "911", "text": "hi"})  # Test Bot: not logged
    log = client.get("/api/admin/audit").json()
    actions = [(e["actor"], e["action"]) for e in log["items"]]
    assert log["total"] == len(log["items"]) and "judy" in log["actors"]
    assert ("judy", f"PUT /api/admin/teams/{team['id']}/feedback") in actions
    assert ("judy", "sign in") in actions
    assert ("admin", "POST /api/admin/teams") in actions
    assert not any("simulate" in a or "/users" in a for _, a in actions)
    assert all(e["actor"] == "judy" for e in client.get("/api/admin/audit?actor=judy").json()["items"])
    assert [e["action"] for e in client.get("/api/admin/audit?kind=sign_ins&actor=judy").json()["items"]] == ["sign in"]
    assert all("sign in" not in e["action"] for e in client.get("/api/admin/audit?kind=changes").json()["items"])
    found = client.get("/api/admin/audit?search=feedback&limit=1").json()
    assert found["total"] == 1 and found["items"][0]["actor"] == "judy"
