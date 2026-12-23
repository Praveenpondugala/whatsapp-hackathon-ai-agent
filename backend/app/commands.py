"""Chat commands that work at any step: help, my status, and opting out of announcements."""

from sqlalchemy.orm import Session

from . import teams
from .db import Team, User, utcnow

HELP_WORDS = {"help", "menu", "commands"}
STATUS_WORDS = {"status", "my status"}
# Not plain "stop": that steps back out of a team step (teams.CANCEL_WORDS).
STOP_WORDS = {"stop updates", "stop announcements", "unsubscribe"}
RESUME_WORDS = {"resume updates", "resume announcements", "subscribe"}

STOPPED_TEXT = ("🔕 You won't get announcements any more. Messages about your registration, team and questions "
                "still arrive.\nSend *resume updates* to turn them back on.")
RESUMED_TEXT = "🔔 Announcements are back on."


def help_text(user: User) -> str:
    lines = ["ℹ️ *What you can send me*", "• Any question about the event"]
    if user.is_registered:
        lines += [
            "• *my status*: your registration, team and score",
            "• *my team*: members and join code",
            "• *problem*: your problem statement",
            "• *leave team*",
            "• *stop updates* / *resume updates*: announcements",
        ]
    else:
        lines.append("• Reply to the question below to finish registering")
    return "\n".join(lines)


def status_text(db: Session, user: User) -> str:
    lines = ["📋 *Your status*", f"✅ Registered: {user.name or user.phone}"]
    team = db.get(Team, user.team_id) if user.team_id else None
    if team:
        lines.append(f"🏆 Team: *{team.name}* ({teams.size_text(db, team)})")
        problem = teams.problem_of(db, team)
        lines.append(f"🎯 Problem statement: {f'*{problem.title}*' if problem else 'not chosen yet'}")
        # Only what the organisers have actually sent: saved drafts stay private.
        if team.feedback_sent_at:
            if team.score is not None:
                lines.append(f"⭐ Score: *{team.score}/100*")
            if team.feedback:
                lines.append(f"💬 Feedback: {team.feedback}")
    else:
        lines.append("🏆 Team: none yet")
    lines.append(f"🔔 Announcements: {'off' if user.opted_out_at else 'on'}")
    return "\n".join(lines)


def reply_for(db: Session, user: User, text: str) -> str | None:
    """The reply to a command, or None if the message isn't one. Unregistered users only get help."""
    word = teams._normalized(text)
    if word in HELP_WORDS:
        return help_text(user)
    if not user.is_registered:
        return None
    if word in STATUS_WORDS:
        return status_text(db, user)
    if word in STOP_WORDS:
        user.opted_out_at = user.opted_out_at or utcnow()
        return STOPPED_TEXT
    if word in RESUME_WORDS:
        user.opted_out_at = None
        return RESUMED_TEXT
    return None
