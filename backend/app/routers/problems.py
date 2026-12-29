"""Problem statements (assigned by an admin or chosen by team leaders on WhatsApp) and feedback for teams."""

from fastapi import Depends, HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .. import jobs, outbound, teams, whatsapp
from ..db import ProblemStatement, SessionLocal, Team, User, get_db, utcnow
from ..inbound import user_lock
from ..schemas import SCORE_MAX, AudienceIn, FeedbackIn, ProblemModeIn, ProblemRejectIn, ProblemStatementIn, TeamProblemIn
from . import admin_router
from .announcements import broadcast
from .teams import team_or_404
from .users import commit_unique

router = admin_router("problems")


def _problem(db: Session, problem_id: int) -> ProblemStatement:
    if (p := db.get(ProblemStatement, problem_id)) is None:
        raise HTTPException(404, "Problem statement not found")
    return p


def _check_title(db: Session, title: str, exclude_id: int | None = None) -> str:
    clean = " ".join(title.split())
    if teams.title_taken(db, clean, exclude_id):
        raise HTTPException(409, "A problem statement with that title already exists")
    return clean


def _has_members(db: Session, team_id: int) -> bool:
    return db.scalar(select(User.id).where(User.team_id == team_id, User.registered_at.is_not(None)).limit(1)) is not None


def _tell_team(db: Session, team: Team, text: str, label: str) -> dict:
    """Message the team's WhatsApp members in the background (an announcement to that team)."""
    return broadcast(db, text, AudienceIn(kind="teams", team_ids=[team.id]), label)


def _tell_team_if_reachable(db: Session, team: Team | None, text: str, label: str) -> dict | None:
    if team is None or not whatsapp.is_configured() or not _has_members(db, team.id):
        return None
    return _tell_team(db, team, text, label)


def _proposal(db: Session, problem_id: int) -> ProblemStatement:
    p = _problem(db, problem_id)
    if p.status != teams.PROPOSED:
        raise HTTPException(400, "This problem statement isn't waiting for approval")
    return p


# ---------- problem statements ----------

@router.get("/problem-statements")
def list_problem_statements(db: Session = Depends(get_db)):
    """Every problem statement (open ones, then proposals waiting for approval) with the teams on it."""
    names: dict[int, list[str]] = {}
    for pid, name in db.execute(select(Team.problem_statement_id, Team.name).where(Team.problem_statement_id.is_not(None))
                                .order_by(Team.name)):
        names.setdefault(pid, []).append(name)
    team_names = dict(db.execute(select(Team.id, Team.name)).all())
    items = teams.problem_statements(db) + teams.problem_statements(db, teams.PROPOSED)
    return {
        "mode": teams.problem_mode(db),
        "teams_total": len(team_names),
        "teams_without": db.scalar(select(func.count(Team.id)).where(Team.problem_statement_id.is_(None))) or 0,
        "items": [{"id": p.id, "title": p.title, "description": p.description, "status": p.status,
                   "max_teams": p.max_teams, "teams": len(names.get(p.id, [])), "team_names": names.get(p.id, []),
                   "proposed_by": team_names.get(p.proposed_by_team_id)} for p in items],
    }


@router.post("/problem-statements")
def create_problem_statement(body: ProblemStatementIn, db: Session = Depends(get_db)):
    p = ProblemStatement(title=_check_title(db, body.title), description=body.description.strip(), max_teams=body.max_teams)
    db.add(p)
    commit_unique(db, "That title")
    return {"id": p.id}


@router.patch("/problem-statements/{problem_id}")
def edit_problem_statement(problem_id: int, body: ProblemStatementIn, db: Session = Depends(get_db)):
    p = _problem(db, problem_id)
    p.title, p.description = _check_title(db, body.title, problem_id), body.description.strip()
    p.max_teams = body.max_teams
    commit_unique(db, "That title")
    return {"id": p.id}


@router.delete("/problem-statements/{problem_id}", status_code=204)
def delete_problem_statement(problem_id: int, db: Session = Depends(get_db)):
    """Teams working on it are left without a problem statement."""
    p = _problem(db, problem_id)
    db.execute(update(Team).where(Team.problem_statement_id == problem_id).values(problem_statement_id=None))
    db.delete(p)
    db.commit()


@router.put("/problem-statements/mode")
def set_problem_mode(body: ProblemModeIn, db: Session = Depends(get_db)):
    """How teams get a problem statement (teams.PROBLEM_MODES)."""
    teams.set_problem_mode(db, body.mode)
    return {"mode": body.mode}


@router.post("/problem-statements/{problem_id}/approve")
def approve_proposal(problem_id: int, db: Session = Depends(get_db)):
    """Accept a team's own problem statement: it stays the team's, and the team is told."""
    p = _proposal(db, problem_id)
    p.status = teams.OPEN
    db.commit()
    job = _tell_team_if_reachable(db, db.get(Team, p.proposed_by_team_id) if p.proposed_by_team_id else None,
                                  f"✅ The organisers approved your problem statement.\n\n{teams.problem_text(p)}",
                                  f"Problem statement approved: {p.title}")
    return {"id": p.id, "job": job}


@router.post("/problem-statements/{problem_id}/reject")
def reject_proposal(problem_id: int, body: ProblemRejectIn, db: Session = Depends(get_db)):
    """Decline a team's own problem statement: it is removed, and the team is told (with the reason)."""
    p = _proposal(db, problem_id)
    team = db.get(Team, p.proposed_by_team_id) if p.proposed_by_team_id else None
    title = p.title
    if team is not None and team.problem_statement_id == p.id:
        team.problem_statement_id = team.problem_source = None
    db.delete(p)
    db.commit()
    reason = f"\n\n{body.reason.strip()}" if body.reason.strip() else ""
    job = _tell_team_if_reachable(db, team, f"❌ The organisers didn't approve *{title}*.{reason}\n\n"
                                  "Your team leader can send *problem* to choose or propose another.", f"Proposal declined: {title}")
    return {"job": job}


@jobs.sender("problem_ask")
def _problem_ask_sender(params: dict):
    def ask(uid: int) -> str:
        with SessionLocal() as wdb, user_lock(wdb, uid):
            u = wdb.get(User, uid)
            team = wdb.get(Team, u.team_id) if u is not None and u.team_id else None
            if team is None or team.problem_statement_id or not teams.can_choose_problem(wdb, u, team):
                return outbound.SKIPPED  # chose one meanwhile, or no longer leader
            message = teams.ask_problem(wdb, u, team)
            wdb.commit()
            return outbound.send_bulk(wdb, u, message)

    return ask, outbound.summarize


@router.post("/problem-statements/ask", status_code=202)
def ask_leaders(db: Session = Depends(get_db)):
    """Send the choice (or the proposal prompt) on WhatsApp to every team leader whose team has no problem statement."""
    if teams.problem_mode(db) == teams.ADMIN_ASSIGNS:
        raise HTTPException(400, "Leaders don't choose while organisers assign problem statements. Change how teams get one first.")
    leader_ids = db.scalars(select(User.id).join(Team, User.team_id == Team.id).where(
        User.is_leader, User.registered_at.is_not(None), Team.problem_statement_id.is_(None)).order_by(User.id)).all()
    db.commit()  # don't hold this request's connection while the workers send

    return jobs.start(jobs.PROBLEM_ASK, "Problem statement choice to team leaders", leader_ids, "problem_ask", {})


# ---------- per team ----------

@router.put("/teams/{team_id}/problem")
def assign_problem(team_id: int, body: TeamProblemIn, db: Session = Depends(get_db)):
    """Assign (or clear) a team's problem statement; optionally tell the team on WhatsApp."""
    team = team_or_404(db, team_id)
    problem = _problem(db, body.problem_statement_id) if body.problem_statement_id is not None else None
    if problem is None or problem.id != team.problem_statement_id:
        teams.drop_proposal(db, team)
    if problem is not None and problem.status == teams.PROPOSED:
        problem.status = teams.OPEN  # assigning a team's proposal approves it
    team.problem_statement_id = problem.id if problem else None
    team.problem_source = teams.SOURCE_ADMIN if problem else None
    db.commit()
    job = None
    if problem and body.notify:
        job = _tell_team_if_reachable(db, team, f"📌 The organisers set your team's problem statement.\n\n{teams.problem_text(problem)}",
                                      f"Problem statement to {team.name}")
    return {"id": team.id, "problem_statement_id": team.problem_statement_id, "job": job}


@router.put("/teams/{team_id}/feedback")
def save_feedback(team_id: int, body: FeedbackIn, db: Session = Depends(get_db)):
    team = team_or_404(db, team_id)
    team.feedback = (body.feedback or "").strip() or None
    team.score = body.score
    db.commit()
    return {"id": team.id, "feedback": team.feedback, "score": team.score}


def feedback_message(team: Team) -> str:
    parts = [f"📝 *Feedback for {team.name}*"]
    if team.feedback:
        parts.append(team.feedback)
    if team.score is not None:
        parts.append(f"⭐ Score: *{team.score}/{SCORE_MAX}*")
    return "\n\n".join(parts)


@router.post("/teams/{team_id}/feedback/send", status_code=202)
def send_feedback(team_id: int, db: Session = Depends(get_db)):
    """Send the saved feedback (and score) to the team's members on WhatsApp."""
    team = team_or_404(db, team_id)
    if not team.feedback and team.score is None:
        raise HTTPException(400, "Save feedback or a score for this team first")
    job = _tell_team(db, team, feedback_message(team), f"Feedback to {team.name}")
    team.feedback_sent_at = utcnow()
    db.commit()
    return job
