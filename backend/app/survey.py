"""Question-set delivery for one participant: which questions are on their phone, which wait, where a reply goes.

State is stored in users.reg_state_json (registered participants never use it for registration again):

    {"items": [{"s": set_id, "q": question_id, "open": true, "at": "<iso>", "resend": false}, ...]}

  open    sent to them and not answered yet. Several questions can be open at once: a new set, or a question
          the admin releases, goes out straight away even if an earlier one is still unanswered.
  waiting (open false) the later questions of an auto-paced set: each goes out when they answer the one before.
  at      when it was sent to them: their own start time for leaderboard speed (fair to the last recipient).
  resend  WhatsApp didn't deliver it (24-hour window closed, send failed): sent again when they next message us.
  sel     a multiple-answer question: option indexes tapped so far, saved as the answer when they tap ✅ Done.

A tap on a button / list row carries its question's id. A typed reply goes to the question they swiped to reply
to (WhatsApp sends its message id as context), otherwise to the question sent to them most recently.
Every function here expects the caller to hold the participant's user_lock (inbound.user_lock), except
send_question, which only sends and records.
"""

import json
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import answers, outbound, whatsapp
from .db import Message, QuestionSet, User, utcnow

REF_PREFIX = "q|"  # messages.ref of a question message: q|<set_id>|<question_id> (also its button ids)


def ref(set_id: str, question_id: str) -> str:
    return f"{REF_PREFIX}{set_id}|{question_id}"


# ---------- state ----------

def get_state(user: User) -> dict:
    """The participant's whole delivery state: {"items": [...]} plus {"notices": [...]} (announcements.py)."""
    if not user.is_registered or not user.reg_state_json:
        return {}
    state = json.loads(user.reg_state_json)
    if "survey" in state:
        # Before open / waiting items: {"survey": [[set_id, question_id], ...], "resend": bool}, first one on screen.
        state = {"items": [{"s": s, "q": q, "open": i == 0, "at": None, "resend": i == 0 and bool(state.get("resend"))}
                           for i, (s, q) in enumerate(state["survey"])]}
    return state


def set_state(user: User, key: str, value: list) -> None:
    """Replace one part of the delivery state, keeping the others."""
    state = {**get_state(user), key: value}
    state = {k: v for k, v in state.items() if v}
    user.reg_state_json = json.dumps(state) if state else None


def load(user: User) -> list[dict]:
    return get_state(user).get("items", [])


def save(user: User, items: list[dict]) -> None:
    set_state(user, "items", items)


def find(items: list[dict], set_id: str, question_id: str) -> dict | None:
    return next((it for it in items if it["s"] == set_id and it["q"] == question_id), None)


def open_items(user: User) -> list[dict]:
    return [it for it in load(user) if it["open"]]


def sent_at(item: dict | None) -> datetime | None:
    return datetime.fromisoformat(item["at"]) if item and item.get("at") else None


def _mark_open(item: dict) -> dict:
    item.update(open=True, at=utcnow().isoformat(), resend=False)
    return item


def add(user: User, set_id: str, pacing: str, question_ids: list[str], skip: set[str]) -> list[dict]:
    """Queue questions of one set (in question order), leaving out any already queued or in `skip` (answered).
    Returns the items to send now, already marked open (caller saves, commits, then sends them).
    manual pacing: every given question opens now. auto: the first opens unless this set already has one open
    or waiting; the rest wait their turn."""
    items = load(user)
    new = [{"s": set_id, "q": q, "open": False, "at": None, "resend": False}
           for q in question_ids if q not in skip and not find(items, set_id, q)]
    if not new:
        return []
    if pacing == "manual":
        opened = [_mark_open(it) for it in new]
    elif any(it["s"] == set_id for it in items):
        opened = []
    else:
        opened = [_mark_open(new[0])]
    save(user, items + new)
    return opened


def mark_resend(user: User, refs: list[tuple[str, str]]) -> None:
    """These open questions didn't reach them: send them again when they next message us."""
    items = load(user)
    for s, q in refs:
        if (it := find(items, s, q)) and it["open"]:
            it.update(resend=True, at=None)  # their clock starts when it actually reaches them
    save(user, items)


# ---------- sets ----------

def release_times(qset: QuestionSet, n_questions: int) -> list[datetime]:
    """When each question went out, for the questions released so far (in question order).
    An auto set releases every question when it is sent; a manual set when the admin releases each one."""
    if qset.status != "sent" or not qset.sent_at:
        return []
    if qset.pacing != "manual":
        return [qset.sent_at] * n_questions
    return [datetime.fromisoformat(t) for t in json.loads(qset.releases_json or "[]")][:n_questions]


# ---------- sending ----------

def find_question(db: Session, set_id: str, question_id: str) -> tuple[QuestionSet | None, dict | None, int]:
    qset = db.get(QuestionSet, set_id)
    if not qset:
        return None, None, 0
    for i, q in enumerate(json.loads(qset.questions_json)):
        if q["id"] == question_id:
            return qset, q, i
    return qset, None, 0


def send_question(db: Session, user: User, set_id: str, question_id: str, out) -> str | bool | None:
    """Send one question and record it (with its ref, so a swipe-reply or delivery report finds it). Commits."""
    qset, q, i = find_question(db, set_id, question_id)
    if not q:
        return None
    total = len(json.loads(qset.questions_json))
    msg = answers.question_message(qset.title or "", i + 1, total, q, qid=ref(set_id, question_id))
    wid = out.put(user.phone, msg, outbound.BROADCAST)
    if wid:
        outbound.record(db, user.id, whatsapp.display_text(msg), outbound.BROADCAST, wid, ref=ref(set_id, question_id))
        db.commit()
    return wid


def deliver(db: Session, user: User, opened: list[dict], out) -> bool:
    """Send items that were just opened (already saved). Any that fail are marked for a resend.
    True if every one was accepted by WhatsApp."""
    failed = [(it["s"], it["q"]) for it in opened if not send_question(db, user, it["s"], it["q"], out)]
    if failed:
        db.refresh(user)
        mark_resend(user, failed)
        db.commit()
    return not failed


def resend_pending(db: Session, user: User, out) -> bool:
    """They messaged us: send again every open question WhatsApp didn't deliver. True if any was resent."""
    items = load(user)
    due = [_mark_open(it) for it in items if it["open"] and it.get("resend")]
    if not due:
        return False
    save(user, items)
    db.commit()
    deliver(db, user, due, out)
    return True


def remove(db: Session, user: User, drop, out) -> list[dict]:
    """Remove the items `drop(item)` matches (answered, answered by an admin, or their set deleted) and send the
    next waiting question of any auto set that now has nothing open. Questions that no longer exist are skipped.
    Returns the removed items."""
    items = load(user)
    removed = [it for it in items if drop(it)]
    if not removed:
        return []
    items = [it for it in items if not drop(it)]
    opened = []
    for set_id in dict.fromkeys(it["s"] for it in removed):
        if any(it["s"] == set_id and it["open"] for it in items):
            continue
        for it in [x for x in items if x["s"] == set_id and not x["open"]]:
            if find_question(db, set_id, it["q"])[1]:
                opened.append(_mark_open(it))
                break
            items.remove(it)  # deleted from its set since it was queued
    save(user, items)
    db.commit()
    deliver(db, user, opened, out)
    return removed


# ---------- where a typed reply goes ----------

def parse_ref(value: str | None) -> tuple[str, str] | None:
    """(set_id, question_id) from a question message's ref, or None for any other message."""
    if not value or not value.startswith(REF_PREFIX):
        return None
    _, set_id, question_id = value.split("|", 2)
    return set_id, question_id


def context_item(db: Session, user: User, context_id: str) -> dict | None:
    """The open question whose message they swiped to reply to, if any."""
    if not context_id:
        return None
    found = parse_ref(db.scalar(select(Message.ref).where(Message.wa_message_id == context_id)))
    return find(open_items(user), *found) if found else None


def reply_target(db: Session, user: User, context_id: str = "") -> dict | None:
    """The open question a typed reply answers: the one they swiped to reply to, else the most recently sent.
    One still waiting for a resend hasn't reached them, so it can't be what they are answering."""
    if (item := context_item(db, user, context_id)) is not None:
        return item
    shown = [it for it in open_items(user) if not it.get("resend")]
    return max(shown, key=lambda it: it.get("at") or "", default=None)


def latest_sent_at(user: User) -> datetime | None:
    """When the most recent open question was sent to them."""
    return max(filter(None, (sent_at(it) for it in open_items(user))), default=None)
