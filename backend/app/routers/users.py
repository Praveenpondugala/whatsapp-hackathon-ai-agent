"""Participants, dashboard stats, shared app settings and the Test Bot."""

from datetime import datetime, time, timedelta

from fastapi import Depends, HTTPException, Query
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import agent, app_settings, exports, llm, registration, teams, whatsapp
from ..config import get_settings
from ..db import Document, Message, ProblemStatement, Team, User, get_db, utcnow
from ..inbound import Outbox, handle
from ..schemas import (
    USERS_PAGE_DEFAULT,
    USERS_PAGE_MAX,
    AppSettingsOut,
    AppSettingsPatch,
    MessageOut,
    SimulateIn,
    SimulateOut,
    UserEditIn,
    UserOut,
    UserPage,
)
from ..workers import inbound_queue
from . import admin_router

router = admin_router("participants")


def commit_unique(db: Session, what: str = "That email, student ID or team name") -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, f"{what} is already used") from None


def registered_count(db: Session, without_team: bool = False) -> int:
    q = select(func.count(User.id)).where(User.registered_at.is_not(None))
    if without_team:
        q = q.where(User.team_id.is_(None))
    return db.scalar(q) or 0


def _user_query(status: str, search: str | None):
    q = select(User)
    if status == "registered":
        q = q.where(User.registered_at.is_not(None))
    elif status == "pending":
        q = q.where(User.registered_at.is_(None))
    if search and search.strip():
        like = f"%{search.strip()}%"
        q = q.where(or_(User.name.ilike(like), User.email.ilike(like), User.phone.ilike(like), User.student_id.ilike(like)))
    return q.order_by(User.registered_at.desc().nulls_last(), User.created_at.desc())


@router.get("/users", response_model=UserPage)
def list_users(
    status: str = Query("registered", pattern="^(registered|pending|all)$"),
    search: str | None = Query(None, max_length=200),
    limit: int = Query(USERS_PAGE_DEFAULT, ge=1, le=USERS_PAGE_MAX),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    """One page of participants, newest first, and how many match in total."""
    q = _user_query(status, search)
    total = db.scalar(select(func.count()).select_from(q.order_by(None).subquery())) or 0
    return {"items": db.scalars(q.limit(limit).offset(offset)).all(), "total": total}


@router.get("/users/export")
def export_users(
    format: str = Query("csv", pattern=exports.FORMAT_PATTERN),
    status: str = Query("registered", pattern="^(registered|pending|all)$"),
    search: str | None = Query(None, max_length=200),
    tz_offset: int = Query(0, ge=-exports.TZ_OFFSET_MAX, le=exports.TZ_OFFSET_MAX),
    db: Session = Depends(get_db),
):
    """Every participant matching the Registered Candidates filter (not only one page), as CSV, Excel or PDF."""
    users = db.scalars(_user_query(status, search)).all()
    extra_cols = list(dict.fromkeys(k for u in users for k in u.extra))  # answers to custom template questions
    headers = ["Name", "Phone No", "Email", "Student ID", "Team", "Role", *extra_cols, "Registered"]
    rows = [
        [u.name, u.phone, u.email, u.student_id, u.team_name,
         ("Leader" if u.is_leader else "Member") if u.team_name else None,
         *(u.extra.get(k) for k in extra_cols),
         exports.local_time(u.registered_at, tz_offset) if u.registered_at else "In progress"]
        for u in users
    ]
    label = {"registered": "Registered candidates", "pending": "Candidates in progress", "all": "All candidates"}[status]
    subtitle = f"{app_settings.event_name(db)} · {len(rows)} {'match' if search else 'total'}" + (
        f' "{search.strip()}"' if search and search.strip() else "")
    return exports.table_response(format, f"candidates-{utcnow():%Y-%m-%d}", label, subtitle, headers, rows)


@router.get("/users/{user_id}/messages", response_model=list[MessageOut])
def user_messages(user_id: int, db: Session = Depends(get_db)):
    if not db.get(User, user_id):
        raise HTTPException(404, "User not found")
    return db.scalars(select(Message).where(Message.user_id == user_id).order_by(Message.id)).all()


@router.patch("/users/{user_id}", response_model=UserOut)
def edit_user(user_id: int, body: UserEditIn, db: Session = Depends(get_db)):
    """Admin correction of a participant's details."""
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(404, "User not found")
    if body.name is not None:
        u.name = body.name.strip() or None
    if body.email is not None:
        email = body.email.strip()
        clean = agent.clean_email(email) if email else None
        if email and not clean:
            raise HTTPException(400, "Invalid email address")
        u.email = clean
    if body.student_id is not None:
        u.student_id = agent.clean_student_id(body.student_id)
    commit_unique(db, "That email or student ID")
    return u


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "User not found")
    teams.leave(db, user)  # hands over team leadership / removes an empty team (no WhatsApp notifications)
    db.execute(delete(Message).where(Message.user_id == user_id))
    db.delete(user)
    db.commit()


TREND_DAYS = 14  # registrations per day shown on the dashboard


def _registrations_by_day(db: Session, since: datetime) -> list[dict]:
    """Registrations per UTC day from `since` to today, zero-filled so the chart has no gaps."""
    day = func.date(User.registered_at)
    counts = {str(d): n for d, n in db.execute(
        select(day, func.count(User.id)).where(User.registered_at >= since).group_by(day)).all()}
    first = since.date()
    return [{"date": (d := first + timedelta(days=i)).isoformat(), "count": counts.get(d.isoformat(), 0)}
            for i in range((utcnow().date() - first).days + 1)]


@router.get("/stats")
def stats(db: Session = Depends(get_db)):
    today_start = datetime.combine(utcnow().date(), time.min, tzinfo=utcnow().tzinfo)
    total = db.scalar(select(func.count(User.id))) or 0
    registered = registered_count(db)
    tpl = registration.active_template(db)
    return {
        "registered": registered,
        "pending": total - registered,
        "registered_today": db.scalar(select(func.count(User.id)).where(User.registered_at >= today_start)) or 0,
        "teams": db.scalar(select(func.count(Team.id))) or 0,
        "teams_with_problem": db.scalar(select(func.count(Team.id)).where(Team.problem_statement_id.is_not(None))) or 0,
        "problem_proposals": db.scalar(select(func.count(ProblemStatement.id)).where(ProblemStatement.status == teams.PROPOSED)) or 0,
        "problem_mode": teams.problem_mode(db),
        "registrations_by_day": _registrations_by_day(db, today_start - timedelta(days=TREND_DAYS - 1)),
        "without_team": registered_count(db, without_team=True),
        "live": teams.get_live(db)["live"],
        "documents": db.scalar(select(func.count(Document.id)).where(Document.status == "ready")) or 0,
        "llm_providers": llm.configured_providers(),
        "whatsapp_configured": whatsapp.is_configured(),
        "active_template": tpl.name if tpl else None,
        # Outgoing WhatsApp messages by delivery status (from Meta's status webhooks)
        "delivery": dict(db.execute(
            select(Message.wa_status, func.count(Message.id)).where(Message.wa_status.is_not(None)).group_by(Message.wa_status)
        ).all()),
        "inbound_queue": inbound_queue.stats(),
    }


# ---------- shared app settings ----------

def _settings_out(db: Session) -> AppSettingsOut:
    s = get_settings()
    return AppSettingsOut(
        **app_settings.get(db),
        whatsapp_configured=whatsapp.is_configured(),
        webhook_signature_check=bool(s.whatsapp_app_secret),
        llm_providers=llm.configured_providers(),
    )


@router.get("/settings", response_model=AppSettingsOut)
def get_app_settings(db: Session = Depends(get_db)):
    return _settings_out(db)


@router.patch("/settings", response_model=AppSettingsOut)
def update_app_settings(body: AppSettingsPatch, db: Session = Depends(get_db)):
    app_settings.update(db, body.model_dump(exclude_none=True))
    return _settings_out(db)


# ---------- test bot ----------

@router.post("/simulate", response_model=SimulateOut)
def simulate(body: SimulateIn, db: Session = Depends(get_db)):
    """Chat with the bot from the admin UI. Runs the real WhatsApp flow; nothing is sent to WhatsApp."""
    if not body.text.strip() and not body.reply_id:
        raise HTTPException(400, "Send a message or tap a button")
    phone = body.phone.lstrip("+")
    # Nothing is sent from here, so running the flow for a number that really messaged the bot would corrupt
    # that person's state (their pending questions would count as delivered, they'd look inside the 24-hour
    # window). Only numbers that have never sent a WhatsApp message to the bot can be simulated.
    if db.scalar(select(Message.id).join(User, User.id == Message.user_id)
                 .where(User.phone == phone, Message.role == "user", Message.wa_message_id.is_not(None)).limit(1)):
        raise HTTPException(409, "That number belongs to a real participant. Use a new number for the Test Bot.")
    cfg = get_settings()
    if cfg.demo_mode and db.scalar(select(User.id).where(User.phone == phone)) is None \
            and (db.scalar(select(func.count(User.id))) or 0) >= cfg.demo_max_participants:
        raise HTTPException(429, "The demo is full of test participants. Please come back later.")
    msg = whatsapp.Inbound(
        phone=phone, message_id="", text=body.text.strip() or None,
        poll_answer=body.reply_id.startswith("q"), reply_id=body.reply_id,
    )
    out = Outbox(send=False)
    handle(db, msg, out)
    user = db.scalar(select(User).where(User.phone == msg.phone))
    if user is not None:
        db.refresh(user)
    return SimulateOut(messages=out.items, user=UserOut.model_validate(user) if user else None)

