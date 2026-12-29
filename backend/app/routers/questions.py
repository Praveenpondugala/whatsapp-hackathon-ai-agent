"""Question sets (single choice, multiple answers, typed answers) sent to every registered participant.

Sets are a shared library: drafts can be edited, sent sets are locked (answers must match the questions
people saw), and any set can be duplicated into a new draft to reuse it. Each send is its own round.
"""

import json
import secrets

from fastapi import Depends, HTTPException, Query
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .. import answers as ans
from .. import audience as audience_mod
from .. import jobs, outbound, survey
from ..db import PollAnswer, QuestionSet, SessionLocal, User, get_db, utcnow
from ..inbound import Outbox, user_lock
from ..schemas import (
    QUESTION_TYPES,
    AdminAnswersIn,
    AudienceIn,
    BroadcastIn,
    BroadcastQuestion,
    PollAnswerOut,
    QuestionSetIn,
    QuestionSetOut,
    SendIn,
)
from . import admin_router, require_whatsapp

router = admin_router("questions")


# ---------- validation ----------

def _clean_questions(questions: list[BroadcastQuestion]) -> list[dict]:
    """Validated, trimmed questions as stored in questions_json. Raises 400 with the first problem."""
    out, seen_ids = [], set()
    for i, q in enumerate(questions, 1):
        qtype = q.type if q.type in QUESTION_TYPES else "poll"
        text = q.text.strip()
        if not text:
            raise HTTPException(400, f"Question {i} is empty")
        if q.id in seen_ids:
            raise HTTPException(400, f"Question {i} has a duplicate id")
        seen_ids.add(q.id)
        options = [o.strip() for o in q.options if o.strip()][:10] if qtype != "text" else []
        correct = [c.strip() for c in q.correct if c.strip()]
        if qtype != "text":
            if len(options) < 2:
                raise HTTPException(400, f"Question {i} needs at least 2 options")
            if any(len(o) > ans.OPTION_MAX for o in options):
                raise HTTPException(400, f"Question {i} has an option longer than {ans.OPTION_MAX} characters (shorten it so it reads well on WhatsApp)")
            if len({ans.norm(o) for o in options}) != len(options):
                raise HTTPException(400, f"Question {i} has duplicate options")
            if any(c not in options for c in correct):
                raise HTTPException(400, f"Question {i}: the correct answer must be one of its options")
            if qtype == "poll" and len(correct) > 1:
                raise HTTPException(400, f"Question {i} is single choice: mark only one correct answer")
        out.append({"id": q.id, "type": qtype, "text": text, "options": options, "correct": correct})
    return out


release_times = survey.release_times


def _out(s: QuestionSet, stats: dict | None = None) -> QuestionSetOut:
    respondents, count = (stats or {}).get(s.id, (0, 0))
    questions = json.loads(s.questions_json)
    released = release_times(s, len(questions))
    return QuestionSetOut(
        id=s.id, title=s.title, status=s.status, questions=questions,
        created_at=s.created_at, updated_at=s.updated_at, sent_at=s.sent_at, copied_from=s.copied_from,
        pacing=s.pacing or "auto", released=len(released), released_at=released,
        respondents=respondents, answers=count,
    )


def _answer_stats(db: Session, set_ids: list[str]) -> dict[str, tuple[int, int]]:
    if not set_ids:
        return {}
    rows = db.execute(
        select(PollAnswer.set_id, func.count(func.distinct(PollAnswer.user_id)), func.count(PollAnswer.id))
        .where(PollAnswer.set_id.in_(set_ids))
        .group_by(PollAnswer.set_id)
    ).all()
    return {sid: (people, n) for sid, people, n in rows}


def _get(db: Session, set_id: str) -> QuestionSet:
    s = db.get(QuestionSet, set_id)
    if not s:
        raise HTTPException(404, "Question set not found")
    return s


# ---------- sending ----------

@jobs.sender("questions")
def _question_sender(params: dict):
    set_id, pacing, question_ids = params["set_id"], params["pacing"], params["question_ids"]

    def send_to(uid: int) -> str:
        with SessionLocal() as wdb:
            with user_lock(wdb, uid):  # they may be answering an earlier question right now
                u = wdb.get(User, uid)
                if u is None:
                    return outbound.FAILED
                if wdb.get(QuestionSet, set_id) is None:
                    return outbound.SKIPPED  # the set was deleted meanwhile
                answered = set(wdb.scalars(
                    select(PollAnswer.question_id).where(PollAnswer.set_id == set_id, PollAnswer.user_id == uid)
                ).all())
                opened = survey.add(u, set_id, pacing, question_ids, skip=answered)
                in_window = outbound.in_service_window(wdb, uid)
                if opened and not in_window and outbound.reengagement_template():
                    survey.mark_resend(u, [(it["s"], it["q"]) for it in opened])
                    wdb.commit()
                    return outbound.send_reengagement(wdb, u)
                wdb.commit()
            if not opened:
                return outbound.SENT  # queued behind this set's open question, or nothing new
            if not survey.deliver(wdb, u, opened, Outbox(bulk=True)):
                return outbound.FAILED  # kept, and sent again when they next message us
            return outbound.SENT if in_window else outbound.OUTSIDE_WINDOW

    return send_to, outbound.summarize


def _send(db: Session, qset: QuestionSet, kind: str, audience: AudienceIn, questions: list[dict] | None = None) -> dict:
    """Start a background job sending questions of the set (default: all) to the audience, straight away: a new
    set or a released question never waits behind an earlier unanswered one (see survey.py).

    The participant's lock is held only while their delivery state changes, not during the WhatsApp call.
    Anyone whose 24-hour window has closed gets the approved re-engagement template instead (if configured);
    their questions are sent when they reply."""
    questions = json.loads(qset.questions_json) if questions is None else questions
    question_ids = [q["id"] for q in questions]
    user_ids = audience_mod.resolve(db, audience)
    set_id, pacing, label = qset.id, qset.pacing or "auto", f"{qset.title or 'Question set'} to {audience_mod.describe(audience)}"
    db.commit()  # don't hold this request's connection while the workers send

    return jobs.start(kind, label, user_ids, "questions",
                      {"set_id": set_id, "pacing": pacing, "question_ids": question_ids})


@router.post("/broadcast")
def broadcast(body: BroadcastIn, db: Session = Depends(get_db)):
    """Save a set and send it in one step (kept for API clients; the dashboard uses /question-sets).
    Questions go out one at a time: the next is sent when the previous is answered."""
    require_whatsapp()
    questions = _clean_questions(body.questions)
    qset = db.get(QuestionSet, body.set_id) or QuestionSet(id=body.set_id, created_at=utcnow())
    qset.title = body.title.strip()
    qset.questions_json = json.dumps(questions)
    qset.status = "sent"
    qset.sent_at = utcnow()
    qset.updated_at = utcnow()
    db.merge(qset)
    db.commit()
    return _send(db, db.get(QuestionSet, body.set_id), jobs.QUESTIONS, AudienceIn())


# ---------- the question set library ----------

@router.get("/question-sets", response_model=list[QuestionSetOut])
def list_sets(status: str | None = Query(None, pattern="^(draft|sent)$"), db: Session = Depends(get_db)):
    """All sets, newest first, with how many participants answered each."""
    q = select(QuestionSet).order_by(func.coalesce(QuestionSet.sent_at, QuestionSet.updated_at).desc())
    if status:
        q = q.where(QuestionSet.status == status)
    sets = db.scalars(q).all()
    stats = _answer_stats(db, [s.id for s in sets])
    return [_out(s, stats) for s in sets]


@router.post("/question-sets", response_model=QuestionSetOut, status_code=201)
def create_set(body: QuestionSetIn, db: Session = Depends(get_db)):
    """Create a draft. Re-posting an id that exists as a draft updates it (safe to retry)."""
    questions = _clean_questions(body.questions)
    set_id = body.id or secrets.token_hex(8)
    existing = db.get(QuestionSet, set_id)
    if existing and existing.status != "draft":
        raise HTTPException(409, "A sent question set with this id already exists")
    s = existing or QuestionSet(id=set_id, status="draft", created_at=utcnow())
    s.title, s.questions_json, s.pacing, s.updated_at = body.title.strip(), json.dumps(questions), body.pacing, utcnow()
    db.add(s)
    db.commit()
    return _out(s)


@router.get("/question-sets/{set_id}", response_model=QuestionSetOut)
def get_set(set_id: str, db: Session = Depends(get_db)):
    s = _get(db, set_id)
    return _out(s, _answer_stats(db, [s.id]))


@router.put("/question-sets/{set_id}", response_model=QuestionSetOut)
def update_set(set_id: str, body: QuestionSetIn, db: Session = Depends(get_db)):
    s = _get(db, set_id)
    if s.status != "draft":
        raise HTTPException(409, "This set has been sent and can't be changed. Duplicate it to make an editable copy.")
    s.title, s.questions_json, s.updated_at = body.title.strip(), json.dumps(_clean_questions(body.questions)), utcnow()
    s.pacing = body.pacing
    db.commit()
    return _out(s)


@router.post("/question-sets/{set_id}/duplicate", response_model=QuestionSetOut, status_code=201)
def duplicate_set(set_id: str, db: Session = Depends(get_db)):
    """A new editable draft with the same questions (new ids, so its answers are kept separately)."""
    src = _get(db, set_id)
    questions = [{**q, "id": secrets.token_hex(6)} for q in json.loads(src.questions_json)]
    title = src.title.strip()
    copy = QuestionSet(
        id=secrets.token_hex(8), status="draft", title=(f"{title} (copy)" if title else "")[:200],
        questions_json=json.dumps(questions), created_at=utcnow(), updated_at=utcnow(), copied_from=src.id,
        pacing=src.pacing or "auto",
    )
    db.add(copy)
    db.commit()
    return _out(copy)


@router.post("/question-sets/{set_id}/send")
def send_set(set_id: str, body: SendIn | None = None, db: Session = Depends(get_db)):
    """Send a draft to the audience (default: every registered participant). A sent set is locked; duplicate it
    to send again; send it to more people with /resend.
    auto: the whole set is queued (the next question follows each answer). manual: only question 1 goes
    out; the admin releases the rest with /release."""
    require_whatsapp()
    s = db.scalar(select(QuestionSet).where(QuestionSet.id == set_id).with_for_update())
    if not s:
        raise HTTPException(404, "Question set not found")
    if s.status != "draft":
        raise HTTPException(409, "This set has already been sent. Duplicate it to send the questions again.")
    questions = _clean_questions([BroadcastQuestion(**q) for q in json.loads(s.questions_json)])  # still valid
    now = utcnow()
    s.status, s.sent_at, s.updated_at = "sent", now, now
    manual = s.pacing == "manual"
    if manual:
        s.releases_json = json.dumps([now.isoformat()])
    db.commit()
    job = _send(db, s, jobs.QUESTIONS, (body or SendIn()).audience, questions[:1] if manual else None)
    return {**job, "set": _out(db.get(QuestionSet, set_id)).model_dump(mode="json")}


@router.post("/question-sets/{set_id}/resend")
def resend_set(set_id: str, body: SendIn, db: Session = Depends(get_db)):
    """Send a sent set's released questions to an audience: people added later, chosen participants, or
    everyone who hasn't finished it. Questions someone already answered or has open are skipped."""
    require_whatsapp()
    s = _get(db, set_id)
    if s.status != "sent":
        raise HTTPException(409, "Send the set first")
    questions = json.loads(s.questions_json)
    released = questions[: len(release_times(s, len(questions)))]
    job = _send(db, s, jobs.QUESTIONS, body.audience, released)
    return {**job, "set": _out(s).model_dump(mode="json")}


@router.post("/question-sets/{set_id}/release")
def release_next(set_id: str, body: SendIn | None = None, db: Session = Depends(get_db)):
    """Manual sets: send the next question to the audience (default: everyone registered), when the admin
    chooses. It goes out at once, even to people who haven't answered the previous one.
    expected_index: the question number (0-based) the admin confirmed; 409 if another admin released it first."""
    body = body or SendIn()
    require_whatsapp()
    # Row lock: a double click can't release two questions.
    s = db.scalar(select(QuestionSet).where(QuestionSet.id == set_id).with_for_update())
    if not s:
        raise HTTPException(404, "Question set not found")
    if s.status != "sent" or s.pacing != "manual":
        raise HTTPException(409, "Only a sent set that you release question by question can do this")
    questions = json.loads(s.questions_json)
    releases = json.loads(s.releases_json or "[]")
    if len(releases) >= len(questions):
        raise HTTPException(409, "Every question in this set has already been sent")
    if body.expected_index is not None and body.expected_index != len(releases):
        raise HTTPException(409, "That question has already been sent (maybe by another admin). Refresh to see the next one.")
    question = questions[len(releases)]
    s.releases_json = json.dumps(releases + [utcnow().isoformat()])
    s.updated_at = utcnow()
    db.commit()
    result = _send(db, s, jobs.RELEASE, body.audience, [question])
    return {**result, "question": question, "set": _out(db.get(QuestionSet, set_id)).model_dump(mode="json")}


@router.delete("/question-sets/{set_id}", status_code=204)
def delete_set(set_id: str, db: Session = Depends(get_db)):
    """Delete a set and its answers. Participants still waiting for its questions won't get them."""
    s = _get(db, set_id)
    db.execute(delete(PollAnswer).where(PollAnswer.set_id == set_id))
    db.delete(s)
    db.commit()
    # Drop its questions from waiting queues; anyone who was looking at one gets their next waiting question.
    waiting = db.scalars(select(User.id).where(User.reg_state_json.contains(set_id))).all()
    db.commit()

    def unqueue(uid: int) -> str:
        with SessionLocal() as wdb, user_lock(wdb, uid):
            if u := wdb.get(User, uid):
                survey.remove(wdb, u, lambda it: it["s"] == set_id, Outbox(bulk=True))
            return "ok"

    if waiting:
        outbound.fan_out(waiting, unqueue)


@router.post("/question-sets/{set_id}/responses", status_code=201)
def add_admin_answers(set_id: str, body: AdminAnswersIn, db: Session = Depends(get_db)):
    """Record answers for a registered participant (e.g. collected on paper). Replaces earlier answers."""
    s = _get(db, set_id)
    if s.status != "sent":
        raise HTTPException(409, "Send the set before recording answers")
    user = db.get(User, body.user_id)
    if not user or not user.is_registered:
        raise HTTPException(404, "Registered participant not found")
    questions = {q["id"]: q for q in json.loads(s.questions_json)}
    # Validate everything before writing anything.
    clean: dict[str, str] = {}
    for qid, value in body.answers.items():
        q = questions.get(qid)
        if not q:
            raise HTTPException(400, "Unknown question")
        answer = ans.normalize_admin_answer(q, value)
        if answer is None:
            if value in ("", [], None):
                continue  # left blank
            raise HTTPException(400, f"Invalid answer for: {q['text'][:60]}")
        clean[qid] = answer
    if not clean:
        raise HTTPException(400, "Answer at least one question")

    uid = user.id
    db.commit()
    with user_lock(db, uid):  # they may be answering on WhatsApp right now
        user = db.get(User, uid)
        db.refresh(user)
        for qid, answer in clean.items():
            row = db.scalar(select(PollAnswer).where(
                PollAnswer.set_id == set_id, PollAnswer.question_id == qid, PollAnswer.user_id == uid
            ))
            if row:
                row.answer, row.answered_at, row.source = answer, utcnow(), "admin"
            else:
                db.add(PollAnswer(set_id=set_id, question_id=qid, user_id=uid, answer=answer, source="admin"))
        db.commit()
        # Answered here, so no longer open on WhatsApp; the next question of the set follows if one is waiting.
        survey.remove(db, user, lambda it: it["s"] == set_id and it["q"] in clean, Outbox())
    return {"saved": len(clean)}


# ---------- answers ----------

@router.get("/responses", response_model=list[PollAnswerOut])
def list_responses(set_id: str | None = None, db: Session = Depends(get_db)):
    """Every saved answer with the participant's name, email and phone. Newest first."""
    q = (
        select(PollAnswer, QuestionSet, User)
        .join(QuestionSet, QuestionSet.id == PollAnswer.set_id)
        .join(User, User.id == PollAnswer.user_id)
        .order_by(PollAnswer.answered_at.desc())
    )
    if set_id:
        q = q.where(PollAnswer.set_id == set_id)
    meta: dict[str, dict[str, dict]] = {}
    out = []
    for a, s, u in db.execute(q).all():
        if s.id not in meta:
            meta[s.id] = {x["id"]: x for x in json.loads(s.questions_json)}
        question = meta[s.id].get(a.question_id, {})
        out.append(PollAnswerOut(
            id=a.id, set_id=s.id, set_title=s.title, question_id=a.question_id,
            question_text=question.get("text", ""), answer=a.answer, answered_at=a.answered_at,
            user_id=u.id, name=u.name, email=u.email, phone=u.phone,
            question_type=question.get("type", "poll"), source=a.source or "whatsapp",
        ))
    return out


@router.get("/leaderboard")
def leaderboard(
    set_id: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """Rank participants by correct answers, then by speed.

    Score = number of correct answers. Ties are broken by total response time: for each correct answer,
    the seconds between the question going out (the set being sent, or the admin releasing that question)
    and the answer arriving. Faster = higher. Questions not released yet are left out.
    Only questions with a correct answer set are scored; a multiple-answer question counts as correct
    only when exactly the right options were picked. Also returns, per question, how many people
    answered and how many got it right (for the bar chart).
    """
    sets_q = select(QuestionSet).where(QuestionSet.status == "sent").order_by(QuestionSet.sent_at)
    if set_id:
        sets_q = sets_q.where(QuestionSet.id == set_id)
    sets = db.scalars(sets_q).all()

    questions, qmap = [], {}
    for s in sets:
        set_questions = json.loads(s.questions_json)
        released = release_times(s, len(set_questions))
        # Only questions that have gone out count; speed is timed from when each one went out.
        for i, (q, sent_at) in enumerate(zip(set_questions, released, strict=False), 1):
            stat = {
                "set_id": s.id, "set_title": s.title, "question_id": q["id"], "number": i, "text": q["text"],
                "type": q.get("type", "poll"), "correct_answers": q.get("correct") or [],
                "scored": bool(q.get("correct")), "answered": 0, "correct": 0,
            }
            if stat["type"] in ("poll", "multi") and q.get("options"):
                # How many people picked each option (an answer matching no current option counts as "other").
                correct = {ans.norm(c) for c in stat["correct_answers"]}
                stat["options"] = [{"option": o, "count": 0, "correct": ans.norm(o) in correct} for o in q["options"]]
                stat["other"] = 0
            questions.append(stat)
            qmap[(s.id, q["id"])] = (stat, q, sent_at)

    players: dict[int, dict] = {}
    rows = db.execute(
        select(PollAnswer, User).join(User, User.id == PollAnswer.user_id).where(PollAnswer.set_id.in_([s.id for s in sets]))
    ).all()
    for a, u in rows:
        entry = qmap.get((a.set_id, a.question_id))
        if not entry:
            continue
        stat, question, sent_at = entry
        stat["answered"] += 1
        if "options" in stat:
            # A multiple-answer reply ("A, C") counts once for every option it picked.
            if stat["type"] == "multi":
                picked = ans.parse_multi(a.answer, question.get("options") or []) or []
            else:
                picked = [a.answer]
            hits = [o for o in stat["options"] if ans.norm(o["option"]) in {ans.norm(x) for x in picked}]
            for o in hits:
                o["count"] += 1
            if not hits:
                stat["other"] += 1
        p = players.setdefault(u.id, {
            "user_id": u.id, "name": u.name, "email": u.email, "phone": u.phone, "team": u.team_name,
            "correct": 0, "answered": 0, "time_seconds": 0.0, "last_answer_at": None,
        })
        p["answered"] += 1
        if p["last_answer_at"] is None or a.answered_at > p["last_answer_at"]:
            p["last_answer_at"] = a.answered_at
        if ans.is_correct(question, a.answer):
            stat["correct"] += 1
            p["correct"] += 1
            # Timed from when it reached this participant (older answers: when the question was released).
            start = a.sent_at or sent_at
            sent = start.replace(tzinfo=None) if start else None
            got = a.answered_at.replace(tzinfo=None)
            p["time_seconds"] += max(0.0, (got - sent).total_seconds()) if sent else 0.0

    ranked = sorted(players.values(), key=lambda p: (-p["correct"], p["time_seconds"], p["user_id"]))
    for i, p in enumerate(ranked, 1):
        p["rank"] = i
        p["time_seconds"] = round(p["time_seconds"], 1)
    start = (page - 1) * page_size
    return {
        "total": len(ranked),
        "page": page,
        "page_size": page_size,
        "pages": max(1, -(-len(ranked) // page_size)),
        "rows": ranked[start : start + page_size],
        "questions": questions,
        "sets": [{"id": s.id, "title": s.title, "sent_at": s.sent_at} for s in sets] if not set_id else None,
    }


@router.delete("/responses", status_code=204)
def delete_responses(set_id: str, user_id: int, db: Session = Depends(get_db)):
    """Delete all of one participant's answers to one question set."""
    db.execute(delete(PollAnswer).where(PollAnswer.set_id == set_id, PollAnswer.user_id == user_id))
    db.commit()
