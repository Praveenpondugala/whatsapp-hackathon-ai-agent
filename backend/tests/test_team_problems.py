"""Teams: problem statements (admin assigned or chosen by the leader on WhatsApp) and feedback."""

import pytest
from test_teams import create_team, go_live

API = "/api/admin"


def add_problem(client, title, description=""):
    r = client.post(f"{API}/problem-statements", json={"title": title, "description": description})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def team_row(client, name="Code Crushers"):
    return next(t for t in client.get(f"{API}/teams").json() if t["name"] == name)


@pytest.fixture
def leader(chat):
    a = chat("910000000201")
    a.register("Priya Shah", "priya@example.com", "S2001")
    return a


@pytest.fixture
def member(chat):
    b = chat("910000000202")
    b.register("Rahul Kumar", "rahul@example.com", "S2002")
    return b


def test_problem_statement_crud_and_unique_titles(client):
    pid = add_problem(client, "Smart Campus", "Use IoT to save energy")
    assert client.post(f"{API}/problem-statements", json={"title": "smart  campus"}).status_code == 409
    assert client.patch(f"{API}/problem-statements/{pid}", json={"title": "Smart Campus 2.0", "description": ""}).status_code == 200
    data = client.get(f"{API}/problem-statements").json()
    assert data["mode"] == "pick"
    assert data["items"] == [{"id": pid, "title": "Smart Campus 2.0", "description": "", "status": "open", "max_teams": None,
                              "teams": 0, "team_names": [], "proposed_by": None}]
    assert client.delete(f"{API}/problem-statements/{pid}").status_code == 204
    assert client.get(f"{API}/problem-statements").json()["items"] == []


def test_leader_chooses_problem_after_creating_team(client, leader, member):
    p1 = add_problem(client, "Smart Campus", "Use IoT to save energy")
    add_problem(client, "Clean Water")
    go_live(client)
    code = create_team(client, leader)
    rows = [b["title"] for m in leader.mine() for b in m["buttons"]]
    assert rows == ["Smart Campus", "Clean Water"]  # the list comes right after the team is created

    member.say("Join a team", "team|join")
    member.say(code)
    leader.tap("Smart Campus")
    assert "Problem statement: *Smart Campus*" in leader.text() and "Use IoT" in leader.text()
    note = next(m for m in leader.last if m["to"] == member.phone)
    assert "*Smart Campus*" in note["text"]
    assert team_row(client)["problem_statement"] == {"id": p1, "title": "Smart Campus", "status": "open"}

    member.say("my team")
    assert "Problem statement: *Smart Campus*" in member.text()
    member.say("problem")  # members see it, only the leader chooses
    assert "Use IoT" in member.text() and not any(m["buttons"] for m in member.mine())


def test_leader_changes_problem_by_number_and_can_cancel(client, leader):
    add_problem(client, "Smart Campus")
    add_problem(client, "Clean Water")
    go_live(client)
    create_team(client, leader)
    leader.say("cancel")
    assert "Send *problem* when you're ready" in leader.text()
    assert team_row(client)["problem_statement"] is None

    leader.say("problem")
    leader.say("2")
    assert "*Clean Water*" in leader.text()
    assert team_row(client)["problem_statement"]["title"] == "Clean Water"


def test_no_choice_when_admin_assigns(client, leader, wa):
    pid = add_problem(client, "Smart Campus")
    assert client.put(f"{API}/problem-statements/mode", json={"mode": "admin"}).json() == {"mode": "admin"}
    go_live(client)
    create_team(client, leader)
    assert not any(m["buttons"] for m in leader.mine())
    leader.say("problem")
    assert "The organisers will share it" in leader.text()

    team = team_row(client)
    r = client.put(f"{API}/teams/{team['id']}/problem", json={"problem_statement_id": pid})
    assert r.status_code == 200 and r.json()["job"]["sent"] == 1  # the team is told on WhatsApp
    assert "*Smart Campus*" in wa.texts_to(leader.phone)[-1]
    assert client.get(f"{API}/problem-statements").json()["items"][0]["teams"] == 1

    client.delete(f"{API}/problem-statements/{pid}")
    assert team_row(client)["problem_statement"] is None


def test_feedback_saved_and_sent_to_team(client, leader, member, wa):
    go_live(client)
    code = create_team(client, leader)
    member.say("Join a team", "team|join")
    member.say(code)
    team = team_row(client)
    url = f"{API}/teams/{team['id']}/feedback"
    assert client.post(f"{url}/send").status_code == 400  # nothing to send yet
    assert client.put(url, json={"score": 101}).status_code == 422

    assert client.put(url, json={"feedback": "  Great demo, tighten the pitch.  ", "score": 87}).status_code == 200
    row = team_row(client)
    assert (row["feedback"], row["score"], row["feedback_sent_at"]) == ("Great demo, tighten the pitch.", 87, None)

    job = client.post(f"{url}/send").json()
    assert job["status"] == "done" and job["sent"] == 2
    for phone in (leader.phone, member.phone):
        text = wa.texts_to(phone)[-1]
        assert "Feedback for Code Crushers" in text and "Great demo" in text and "87/100" in text
    assert team_row(client)["feedback_sent_at"] is not None


# ---------- modes, proposals, limits, asking leaders ----------

def set_mode(client, mode):
    assert client.put(f"{API}/problem-statements/mode", json={"mode": mode}).status_code == 200


def test_team_proposes_its_own_and_admin_approves(client, leader, member):
    set_mode(client, "propose")
    go_live(client)
    code = create_team(client, leader)
    member.say("Join a team", "team|join")
    member.say(code)
    assert "title" in leader.text().lower()  # nothing to pick: straight to proposing
    leader.say("Campus Food Waste Tracker")
    leader.say("Canteens throw away food every day; we predict demand.")
    assert "approval" in leader.text()
    assert any("proposed" in m["text"] for m in leader.last if m["to"] == member.phone)
    proposal = next(p for p in client.get(f"{API}/problem-statements").json()["items"] if p["status"] == "proposed")
    assert proposal["proposed_by"] == "Code Crushers" and team_row(client)["problem_statement"]["status"] == "proposed"
    assert client.post(f"{API}/problem-statements/{proposal['id']}/approve").status_code == 200
    assert team_row(client)["problem_statement"]["status"] == "open"


def test_rejected_proposal_frees_the_team_and_tells_why(client, leader, wa):
    set_mode(client, "pick_or_propose")
    add_problem(client, "Smart Campus")
    go_live(client)
    create_team(client, leader)
    leader.say("✍️ Propose our own", "team|problem|new")
    leader.say("Our Own Idea")
    leader.say("skip")
    pid = next(p["id"] for p in client.get(f"{API}/problem-statements").json()["items"] if p["status"] == "proposed")
    assert client.post(f"{API}/problem-statements/{pid}/reject", json={"reason": "Too close to Smart Campus"}).status_code == 200
    assert team_row(client)["problem_statement"] is None
    assert any("Too close to Smart Campus" in t for t in wa.texts_to(leader.phone))
    assert client.post(f"{API}/problem-statements/{pid}/approve").status_code == 404


def test_full_problem_is_not_offered_and_leaders_can_be_asked(client, chat, leader, wa):
    set_mode(client, "pick")
    full = client.post(f"{API}/problem-statements", json={"title": "Only One", "max_teams": 1}).json()["id"]
    add_problem(client, "Open To All")
    go_live(client)
    create_team(client, leader)
    leader.tap("Only One")
    other = chat("910000000203")
    other.register("Asha Rao", "asha@example.com", "S2003")
    create_team(client, other, "Byte Club")
    rows = [b["title"] for m in other.last for b in m["buttons"]]
    assert "Open To All" in rows and "Only One" not in rows
    other.say("cancel")
    job = client.post(f"{API}/problem-statements/ask").json()
    assert job["status"] == "done" and job["total"] == 1  # only Byte Club's leader has no problem statement
    assert team_row(client)["problem_statement"]["id"] == full
    set_mode(client, "admin")
    assert client.post(f"{API}/problem-statements/ask").status_code == 400
