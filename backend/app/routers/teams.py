"""Teams (admin view and edits), team size limits and going live (phase 2: team formation)."""

import json

from fastapi import Depends, HTTPException, Query
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from .. import agent, app_settings, exports, jobs, outbound, teams, whatsapp
from ..config import get_settings
from ..db import SessionLocal, Team, TeamMember, User, get_db, utcnow
from ..inbound import user_lock
from ..schemas import LiveIn, LockIn, MemberIn, TeamIn, TeamSettings, TeamSettingsOut
from . import admin_router, require_whatsapp
from .users import commit_unique, registered_count

router = admin_router("teams")


def _person(x, role: str, kind: str) -> dict:
    return {
        "id": x.id,
        "role": role,
        "kind": kind,  # "user" = registered on WhatsApp (edit in Registered Candidates), "entered" = typed in
        "name": x.name,
        "email": x.email,
        "student_id": x.student_id,
        "phone": x.phone,
        "extra": json.loads(x.extra_json) if x.extra_json else {},
    }


def _clean_member(body: MemberIn) -> dict:
    email = (body.email or "").strip()
    clean_email = agent.clean_email(email) if email else None
    if email and not clean_email:
        raise HTTPException(400, "Invalid email address")
    return {
        "name": body.name.strip(),
        "email": clean_email,
        "student_id": agent.clean_student_id(body.student_id or ""),
        "phone": (body.phone or "").strip() or None,
    }


def team_or_404(db: Session, team_id: int) -> Team:
    t = db.get(Team, team_id)
    if not t:
        raise HTTPException(404, "Team not found")
    return t


def _unique_name(db: Session, name: str, exclude_id: int | None = None) -> str:
    clean = agent.clean_team_name(name)
    if not clean:
        raise HTTPException(400, "Please use a team name of 2-60 characters")
    if teams.find_by_name(db, clean, exclude_id):
        raise HTTPException(409, "A team with that name already exists")
    return clean


def _all_teams(db: Session) -> list[dict]:
    cfg = teams.get_team_settings(db)
    all_locked = teams.all_locked(db)
    leaders: dict[int, User] = {}
    members: dict[int, list] = {}
    for u in db.scalars(select(User).where(User.team_id.is_not(None)).order_by(User.updated_at, User.id)):
        if u.is_leader and u.team_id not in leaders:
            leaders[u.team_id] = u
        else:
            members.setdefault(u.team_id, []).append(_person(u, "member", "user"))
    for m in db.scalars(select(TeamMember).order_by(TeamMember.id)):
        members.setdefault(m.team_id, []).append(_person(m, "member", "entered"))
    problems = {p.id: {"id": p.id, "title": p.title, "status": p.status}
                for p in teams.problem_statements(db) + teams.problem_statements(db, teams.PROPOSED)}
    out = []
    for t in db.scalars(select(Team).order_by(Team.id)):
        size = len(members.get(t.id, [])) + (1 if t.id in leaders else 0)
        out.append({
            "id": t.id,
            "code": f"Team{t.id:03d}",
            "join_code": t.join_code,
            "name": t.name,
            "locked": t.locked or all_locked,
            "created_at": t.created_at,
            "problem_statement": problems.get(t.problem_statement_id),
            "problem_source": t.problem_source,
            "feedback": t.feedback,
            "score": t.score,
            "feedback_sent_at": t.feedback_sent_at,
            "leader": _person(leaders[t.id], "leader", "user") if t.id in leaders else None,
            "members": members.get(t.id, []),
            "size": size,
            "min_members": cfg["team_min_members"],
            "max_members": cfg["team_max_members"],
        })
    return out


@router.get("/teams")
def list_teams(db: Session = Depends(get_db)):
    return _all_teams(db)


@router.get("/teams/export")
def export_teams(
    format: str = Query("csv", pattern=exports.FORMAT_PATTERN),
    db: Session = Depends(get_db),
):
    """Every team, one row per person (a team nobody has joined yet gets one row), as CSV, Excel or PDF."""
    headers = ["Team code", "Join code", "Team", "Problem statement", "Score", "Feedback",
               "Role", "Name", "Email", "Student ID", "Phone"]
    rows, people = [], 0
    for t in _all_teams(db):
        team = [t["code"], t["join_code"], t["name"], (t["problem_statement"] or {}).get("title"), t["score"], t["feedback"]]
        persons = [p for p in (t["leader"], *t["members"]) if p]
        people += len(persons)
        rows += [[*team, p["role"].capitalize(), p["name"], p["email"], p["student_id"], p["phone"]] for p in persons]
        if not persons:
            rows.append([*team, None, None, None, None, None])
    teams_count = len({r[0] for r in rows})
    subtitle = f"{app_settings.event_name(db)} · {teams_count} team{'' if teams_count == 1 else 's'} · {people} people"
    return exports.table_response(format, f"teams-{utcnow():%Y-%m-%d}", "Teams", subtitle, headers, rows)


@router.post("/teams")
def create_team(body: TeamIn, db: Session = Depends(get_db)):
    name = _unique_name(db, body.name)
    t = Team(name=name, join_code=teams.new_join_code(db, name))
    db.add(t)
    commit_unique(db, "That team name")
    return {"id": t.id, "join_code": t.join_code}


@router.patch("/teams/{team_id}")
def rename_team(team_id: int, body: TeamIn, db: Session = Depends(get_db)):
    t = team_or_404(db, team_id)
    t.name = _unique_name(db, body.name, exclude_id=team_id)
    commit_unique(db, "That team name")
    return {"id": t.id}


@router.get("/teams/lock")
def lock_all_status(db: Session = Depends(get_db)):
    return {"locked": teams.all_locked(db)}


@router.put("/teams/lock")
def lock_all_teams(body: LockIn, db: Session = Depends(get_db)):
    """Lock all teams: only admins can change teams. On WhatsApp nobody can create, join or leave a team, including
    teams created later by an admin. Unlocking also clears every single-team lock."""
    teams.set_all_locked(db, body.locked)
    if not body.locked:
        db.execute(update(Team).values(locked=False))
    db.commit()
    return {"locked": body.locked}


@router.put("/teams/{team_id}/lock")
def lock_team(team_id: int, body: LockIn, db: Session = Depends(get_db)):
    """A locked team can't be joined with its code and its members can't leave on WhatsApp. Admins can still edit it."""
    t = team_or_404(db, team_id)
    t.locked = body.locked
    db.commit()
    return {"id": t.id, "locked": t.locked}


@router.delete("/teams/{team_id}", status_code=204)
def delete_team(team_id: int, db: Session = Depends(get_db)):
    """Members registered on WhatsApp stay registered and can create / join another team."""
    t = team_or_404(db, team_id)
    for u in db.scalars(select(User).where(User.team_id == team_id)):
        u.team_id, u.is_leader, u.awaiting = None, False, None
    db.execute(delete(TeamMember).where(TeamMember.team_id == team_id))
    db.delete(t)
    db.commit()


@router.post("/teams/{team_id}/members")
def add_member(team_id: int, body: MemberIn, db: Session = Depends(get_db)):
    team_or_404(db, team_id)
    m = TeamMember(team_id=team_id, **_clean_member(body))
    db.add(m)
    commit_unique(db, "That email or student ID")
    return {"id": m.id}


@router.patch("/team-members/{member_id}")
def edit_member(member_id: int, body: MemberIn, db: Session = Depends(get_db)):
    m = db.get(TeamMember, member_id)
    if not m:
        raise HTTPException(404, "Member not found")
    for k, v in _clean_member(body).items():
        setattr(m, k, v)
    commit_unique(db, "That email or student ID")
    return {"id": m.id}


@router.delete("/team-members/{member_id}", status_code=204)
def delete_member(member_id: int, db: Session = Depends(get_db)):
    db.execute(delete(TeamMember).where(TeamMember.id == member_id))
    db.commit()


@router.delete("/teams/{team_id}/users/{user_id}", status_code=204)
def remove_user_from_team(team_id: int, user_id: int, db: Session = Depends(get_db)):
    """Take a WhatsApp-registered participant (leader or member) off a team.

    They stay registered and can create / join another team; leadership is handed over, and an empty team is removed.
    """
    user = db.get(User, user_id)
    if not user or user.team_id != team_id:
        raise HTTPException(404, "Member not found in this team")
    team_name = team_or_404(db, team_id).name
    notes = teams.leave(db, user)
    db.commit()
    if whatsapp.is_configured():  # best effort: the removal is already saved
        msgs = [teams.text_msg(f"ℹ️ The organisers removed you from *{team_name}*.")]
        if prompt := teams.pending_prompt(db, user):
            msgs.append(prompt)
        for m in msgs:
            whatsapp.send_message(user.phone, m)
        for phone, text in notes:
            whatsapp.send_text(phone, text)


# ---------- team size ----------

def _team_settings_out(db: Session) -> TeamSettingsOut:
    return TeamSettingsOut(values=TeamSettings(**teams.get_team_settings(db)), defaults=TeamSettings(**teams.default_settings()))


@router.get("/team/settings", response_model=TeamSettingsOut)
def get_team_settings(db: Session = Depends(get_db)):
    return _team_settings_out(db)


@router.put("/team/settings", response_model=TeamSettingsOut)
def update_team_settings(body: TeamSettings, db: Session = Depends(get_db)):
    teams.save_team_settings(db, body.model_dump())
    return _team_settings_out(db)


@router.delete("/team/settings", response_model=TeamSettingsOut)
def reset_team_settings(db: Session = Depends(get_db)):
    teams.reset_team_settings(db)
    return _team_settings_out(db)


# ---------- going live ----------

def _live_out(db: Session) -> dict:
    s = get_settings()
    return {
        **teams.get_live(db),
        "default_message": teams.DEFAULT_LIVE_MESSAGE,
        "event_name": app_settings.event_name(db),
        "template_name": s.whatsapp_reengagement_template_name or None,
        "whatsapp_configured": whatsapp.is_configured(),
        "registered": registered_count(db),
        "without_team": registered_count(db, without_team=True),
        "teams": db.scalar(select(func.count(Team.id))) or 0,
    }


NAMES_SHOWN = 20  # participants named in a job result (failed / outside the window), for the admin to follow up


def _push_team_choice(db: Session, kind: str) -> dict:
    """Start a background job sending the create / join team message to every registered participant without a team.

    Sent in parallel (BROADCAST_CONCURRENCY at a time, within the WhatsApp rate limit), so 250 people get
    it within seconds. Button messages only reach people who messaged us in the last 24 hours: anyone else
    gets the approved re-engagement template if one is configured (their reply then gets the buttons),
    otherwise they are reported in outside_window (WhatsApp accepts the message but drops it, error 131047).
    """
    text = teams.live_message(db)
    user_ids = db.scalars(
        select(User.id).where(User.registered_at.is_not(None), User.team_id.is_(None)).order_by(User.id)
    ).all()
    db.commit()  # don't hold this request's connection while the workers send
    return jobs.start(kind, "Create / join team message to participants without a team", user_ids,
                      "team_choice", {"text": text})


@jobs.sender("team_choice")
def _team_choice_sender(params: dict):
    text = params["text"]

    def push(uid: int) -> str:
        with SessionLocal() as wdb, user_lock(wdb, uid):
            u = wdb.get(User, uid)
            if u is None or u.team_id is not None or not u.is_registered:
                return outbound.SKIPPED  # joined a team in the meantime
            u.awaiting = None  # start at the create / join choice
            wdb.commit()
            return outbound.send_bulk(wdb, u, teams.buttons_msg(text))

    def finish(ids: list, results: list) -> dict:
        def listed(outcome: str) -> list[str]:
            uids = [uid for uid, r in zip(ids, results, strict=False) if (r or outbound.FAILED) == outcome][:NAMES_SHOWN]
            with SessionLocal() as wdb:
                users = [(uid, wdb.get(User, uid)) for uid in uids]
                return [(u.name or whatsapp.mask(u.phone)) if u else f"participant #{uid}" for uid, u in users]
        return {
            **outbound.summarize(ids, results),
            "failed_names": listed(outbound.FAILED),
            "outside_window_names": listed(outbound.OUTSIDE_WINDOW),
        }

    return push, finish


@router.get("/live")
def live_status(db: Session = Depends(get_db)):
    return _live_out(db)


@router.post("/live")
def go_live(body: LiveIn, db: Session = Depends(get_db)):
    """Put the hackathon live and push the create / join team message to everyone registered without a team."""
    require_whatsapp()
    if teams.all_locked(db):
        raise HTTPException(400, "Teams are locked. Unlock them in the Teams tab before going live")
    teams.set_live(db, True, body.message)
    return {"push": _push_team_choice(db, jobs.GO_LIVE), **_live_out(db)}


@router.post("/live/remind")
def remind_live(db: Session = Depends(get_db)):
    """Send the create / join message again to everyone registered who still has no team."""
    require_whatsapp()
    if not teams.get_live(db)["live"]:
        raise HTTPException(400, "Team formation isn't open yet")
    if teams.all_locked(db):
        raise HTTPException(400, "Teams are locked. Unlock them to let participants create or join teams")
    return {"push": _push_team_choice(db, jobs.REMIND), **_live_out(db)}


@router.put("/live/message")
def save_live_message(body: LiveIn, db: Session = Depends(get_db)):
    teams.set_live(db, teams.get_live(db)["live"], body.message or "")
    return _live_out(db)


@router.delete("/live")
def stop_live(db: Session = Depends(get_db)):
    """Close team formation. Existing teams stay; create / join is no longer offered."""
    teams.set_live(db, False)
    return _live_out(db)
