"""Who an admin send goes to (questions, announcements): always registered participants only."""

import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import survey
from .db import PollAnswer, QuestionSet, User
from .schemas import AudienceIn

LABELS = {
    "all": "everyone registered",
    "users": "{n} chosen participants",
    "teams": "{n} chosen teams",
    "no_team": "participants without a team",
    "not_answered": "participants who haven't finished a question set",
}


def resolve(db: Session, audience: AudienceIn) -> list[int]:
    """User ids in the audience, in id order."""
    q = select(User.id).where(User.registered_at.is_not(None)).order_by(User.id)
    if audience.kind == "users":
        q = q.where(User.id.in_(audience.user_ids))
    elif audience.kind == "teams":
        q = q.where(User.team_id.in_(audience.team_ids))
    elif audience.kind == "no_team":
        q = q.where(User.team_id.is_(None))
    elif audience.kind == "not_answered":
        qset = db.get(QuestionSet, audience.set_id)
        released = len(survey.release_times(qset, len(json.loads(qset.questions_json)))) if qset else 0
        answered = (select(func.count(PollAnswer.id))
                    .where(PollAnswer.set_id == audience.set_id, PollAnswer.user_id == User.id)
                    .scalar_subquery())
        q = q.where(answered < released)
    return list(db.scalars(q).all())


def without_opted_out(db: Session, user_ids: list[int]) -> list[int]:
    """Drop participants who turned announcements off."""
    out = set(db.scalars(select(User.id).where(User.opted_out_at.is_not(None))).all())
    return [i for i in user_ids if i not in out]


def describe(audience: AudienceIn) -> str:
    n = len(audience.user_ids) if audience.kind == "users" else len(audience.team_ids)
    return LABELS[audience.kind].format(n=n)
