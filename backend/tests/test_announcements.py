"""Announcements, audiences, background broadcast jobs and resending questions to chosen participants."""

from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.config import get_settings
from app.db import Message, SessionLocal, User, utcnow

POLL = {"id": "p1", "type": "poll", "text": "Team size?", "options": ["3", "4", "5"], "correct": ["4"]}
TEXT = {"id": "t1", "type": "text", "text": "Your role?"}


@pytest.fixture
def people(chat):
    a, b, c = chat("910000000601"), chat("910000000602"), chat("910000000603")
    a.register("Asha Rao", "asha@example.com", "S6001")
    b.register("Bala Das", "bala@example.com", "S6002")
    c.register("Chen Li", "chen@example.com", "S6003")
    return a, b, c


def user_id(phone: str) -> int:
    with SessionLocal() as db:
        return db.scalar(select(User.id).where(User.phone == phone))


def announce(client, text, **audience):
    r = client.post("/api/admin/announcements", json={"text": text, "audience": audience or {"kind": "all"}})
    assert r.status_code == 202, r.text
    return r.json()


def test_announcement_to_everyone_is_a_finished_job_with_counts(client, people, wa):
    job = announce(client, "*Lunch* is served in Hall B 🍕")
    assert job["status"] == "done" and job["kind"] == "announcement" and job["sent"] == 3
    assert all("*Lunch* is served in Hall B" in wa.texts_to(p.phone)[-1] for p in people)
    assert client.get(f"/api/admin/jobs/{job['id']}").json()["sent"] == 3
    [ann] = client.get("/api/admin/announcements").json()
    assert ann["job"]["id"] == job["id"] and ann["audience"]["kind"] == "all"


def test_announcement_reaches_only_the_chosen_participants(client, people, wa):
    a, b, c = people
    job = announce(client, "Please come to the help desk", kind="users", user_ids=[user_id(b.phone)])
    assert job["total"] == 1
    assert "help desk" in wa.texts_to(b.phone)[-1]
    assert not any("help desk" in t for t in wa.texts_to(a.phone) + wa.texts_to(c.phone))


def test_audience_by_team_and_without_team(client, people):
    a, b, c = people
    client.post("/api/admin/live", json={})
    a.say("Create new team", "team|create")
    a.say("Code Crushers")
    team_id = client.get("/api/admin/teams").json()[0]["id"]
    count = lambda **aud: client.post("/api/admin/audience/count", json=aud).json()["count"]  # noqa: E731
    assert count(kind="teams", team_ids=[team_id]) == 1
    assert count(kind="no_team") == 2
    assert client.post("/api/admin/audience/count", json={"kind": "users"}).status_code == 422  # needs ids


def test_announcement_outside_window_uses_template_then_arrives_when_they_reply(client, people, wa, monkeypatch):
    a, _, _ = people
    monkeypatch.setattr(get_settings(), "whatsapp_reengagement_template_name", "hello_again")
    with SessionLocal() as db:  # their last message was two days ago
        db.execute(update(Message).where(Message.user_id == user_id(a.phone)).values(created_at=utcnow() - timedelta(days=2)))
        db.commit()
    job = announce(client, "Final demo at 5 PM", kind="users", user_ids=[user_id(a.phone)])
    assert job["via_template"] == 1 and wa.sent[-1][1]["type"] == "template"
    a.say("hi")  # they reply to the template
    assert "Final demo at 5 PM" in a.text()


def test_resend_reaches_only_those_who_have_not_finished(client, people, wa):
    a, b, c = people
    s = client.post("/api/admin/question-sets", json={"title": "Quiz", "questions": [POLL]}).json()
    client.post(f"/api/admin/question-sets/{s['id']}/send", json={"audience": {"kind": "users", "user_ids": [user_id(a.phone)]}})
    assert "Team size?" in wa.texts_to(a.phone)[-1] and not any("Team size?" in t for t in wa.texts_to(b.phone))
    a.say("4", f"q|{s['id']}|p1|1")
    r = client.post(f"/api/admin/question-sets/{s['id']}/resend", json={"audience": {"kind": "not_answered", "set_id": s["id"]}})
    assert r.status_code == 200 and r.json()["total"] == 2  # b and c; a already answered
    assert "Team size?" in wa.texts_to(b.phone)[-1] and "Team size?" in wa.texts_to(c.phone)[-1]


def test_release_with_a_stale_question_number_is_refused(client, people):
    s = client.post("/api/admin/question-sets", json={"questions": [TEXT, POLL], "pacing": "manual"}).json()
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    assert client.post(f"/api/admin/question-sets/{s['id']}/release", json={"expected_index": 1}).status_code == 200
    assert client.post(f"/api/admin/question-sets/{s['id']}/release", json={"expected_index": 1}).status_code == 409


def test_interrupted_jobs_are_marked_at_startup(client, people):
    from app import jobs
    from app.db import BroadcastJob

    with SessionLocal() as db:
        db.add(BroadcastJob(id="stuck1", kind=jobs.ANNOUNCEMENT, status=jobs.RUNNING, total=5))
        db.commit()
    jobs.resume()  # no saved send instructions: it can't carry on
    assert client.get("/api/admin/jobs/stuck1").json()["status"] == "interrupted"


def test_duplicate_titles_after_the_cut_are_made_distinct():
    from app import whatsapp

    titles = whatsapp.clip_unique(["Machine learning track", "Machine learning tracks", "Web"], whatsapp.BUTTON_TITLE_MAX)
    assert len(set(titles)) == 3 and all(len(t) <= whatsapp.BUTTON_TITLE_MAX for t in titles)


def test_a_send_cut_short_by_a_restart_carries_on(client, people, wa):
    import json

    from sqlalchemy import select

    from app import jobs
    from app.db import Announcement, BroadcastJob, BroadcastRecipient, User

    with SessionLocal() as db:
        ids = db.scalars(select(User.id).where(User.registered_at.is_not(None)).order_by(User.id)).all()
        ann = Announcement(text="Lunch is served", audience_json="{}")
        db.add(ann)
        db.flush()
        spec = {"task": "announcement", "params": {"announcement_id": ann.id, "optional": True}}
        db.add(BroadcastJob(id="cut1", kind=jobs.ANNOUNCEMENT, status=jobs.RUNNING, total=len(ids), spec_json=json.dumps(spec)))
        db.flush()
        # The first was done, the second was being sent when the server stopped, the rest were waiting.
        for i, uid in enumerate(ids):
            db.add(BroadcastRecipient(job_id="cut1", user_id=uid, outcome={0: "sent", 1: jobs.SENDING}.get(i)))
        db.commit()
    before = len(wa.bulk)

    jobs.resume()

    job = client.get("/api/admin/jobs/cut1").json()
    assert job["status"] == "done" and job["done"] == len(ids)
    assert job["sent"] == len(ids) - 1 and job["unconfirmed"] == 1 and job["failed"] == 1
    assert len(wa.bulk) - before == len(ids) - 2  # nobody already reached or in flight is sent to again
    with SessionLocal() as db:
        assert db.scalars(select(BroadcastRecipient)).all() == []
