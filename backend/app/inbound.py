"""Routing of inbound WhatsApp messages.

    poll tap ("q|set|question|option")      -> saved as a question-set answer
    not registered                          -> registration template (registration.py); questions -> RAG
    registered, team flow pending / command -> team formation (teams.py)
    registered, a question set is open      -> a typed reply that fits it is saved as the answer (survey.py)
    registered, anything else               -> RAG answer (agent.py) + whatever is still pending

Every outgoing message goes through an Outbox: the webhook sends for real, the admin "Test Bot" only
records. Messages for one participant are processed one at a time (see user_lock).
"""

import json
import logging
from contextlib import contextmanager
from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import agent, announcements, answers, app_settings, commands, outbound, registration, survey, teams, whatsapp
from .db import Message, PollAnswer, QuestionSet, SessionLocal, User, lock_engine, utcnow
from .schemas import SimulatedMessage

log = logging.getLogger(__name__)

REPLY_WITH_TEXT = {"type": "text", "text": "Please reply with text. 🙏"}
SORRY_TEXT = "😕 Sorry, something went wrong on our side while handling your message. Please send it again in a minute."


class Outbox:
    """Collects outgoing messages; sends them through WhatsApp unless simulating from the admin UI."""

    def __init__(self, send: bool = True, bulk: bool = False):
        self.send = send
        self.bulk = bulk  # broadcast: yields to conversation replies (whatsapp._broadcast_limiter)
        self.items: list[SimulatedMessage] = []

    def typing(self, message_id: str) -> None:
        """Show "typing…" on their phone before a slow (LLM) answer."""
        if self.send and message_id:
            whatsapp.show_typing(message_id)

    def put(self, phone: str, msg: dict, provider: str | None = None, sources: list[str] | None = None) -> str | bool | None:
        """WhatsApp message id (or True when simulating) if accepted, else None."""
        ok = whatsapp.send_message(phone, msg, self.bulk) if self.send else True
        options = msg.get("buttons") or msg.get("rows") or []
        self.items.append(SimulatedMessage(
            to=phone, type=msg["type"], text=whatsapp.display_text(msg), provider=provider, sources=sources or [],
            buttons=[{"id": o["id"], "title": o["title"]} for o in options],
        ))
        return ok


@contextmanager
def user_lock(db: Session, user_id: int):
    """Serialize work on one participant across threads / processes.

    Postgres advisory lock held on its own connection: the session commits several times while the
    message is processed and may switch connections, so it can't hold a session-level lock itself.
    No-op on other databases (tests use SQLite).
    """
    if db.bind.dialect.name != "postgresql":
        yield
        return
    with lock_engine.connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": user_id})
        conn.commit()
        try:
            yield
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": user_id})
            conn.commit()


def _record(db: Session, user: User, msg_text: str, provider: str, sources: list[str] | None = None, wa_id=None) -> None:
    outbound.record(db, user.id, msg_text, provider, wa_id, agent.sources_json(sources or []))


def reply(db: Session, user: User, messages: list[dict], out: Outbox, provider: str = outbound.TEMPLATE, answer=None) -> None:
    """Send messages to the user and store them. `answer` (an agent.Answer) goes first if given."""
    # Each message is saved right after it is sent, so WhatsApp's delivery report (which can arrive
    # within a second) finds its row.
    if answer is not None:
        wid = out.put(user.phone, {"type": "text", "text": answer.text}, answer.provider, answer.sources)
        _record(db, user, answer.text, answer.provider, answer.sources, wid)
        db.commit()
    for m in messages:
        wid = out.put(user.phone, m, provider)
        _record(db, user, m["text"], provider, wa_id=wid)
        db.commit()
    db.commit()


def notify(db: Session, notes: list[tuple[str, str]], out: Outbox) -> None:
    """Messages to other participants (e.g. the team leader when someone joins)."""
    for phone, note in notes:
        wid = out.put(phone, {"type": "text", "text": note}, outbound.TEAM)
        if (u := db.scalar(select(User).where(User.phone == phone))) is not None:
            _record(db, u, note, outbound.TEAM, wa_id=wid)
    db.commit()


# ---------- question sets (delivery state: survey.py) ----------

find_question = survey.find_question  # used by the questions router


def _more_to_release(qset: QuestionSet | None) -> bool:
    """A set the admin sends question by question, with questions not sent yet."""
    if not qset or qset.pacing != "manual":
        return False
    return len(json.loads(qset.releases_json or "[]")) < len(json.loads(qset.questions_json))


def store_answer(
    db: Session, user: User, set_id: str, question_id: str, answer: str, out: Outbox, confirmed: bool = False
) -> None:
    """Save an answer and send the next waiting question of its set. When that set has nothing left for them,
    close politely: "next question soon" (the admin hasn't released it yet) or "all done".
    confirmed = an "answer saved" reply was already sent.

    A question with a correct answer keeps the first answer: once the answer is revealed nobody can go back and
    tap the right option. Other questions can be changed by answering again."""
    qset, question, _ = survey.find_question(db, set_id, question_id)
    if not question:
        return
    item = survey.find(survey.load(user), set_id, question_id)
    row = db.scalar(select(PollAnswer).where(
        PollAnswer.set_id == set_id, PollAnswer.question_id == question_id, PollAnswer.user_id == user.id
    ))
    if row:
        if row.answer == answer or question.get("correct"):
            return  # a re-delivered tap (keep the original time), or a scored question: first answer counts
        row.answer, row.answered_at = answer, utcnow()
    else:
        db.add(PollAnswer(set_id=set_id, question_id=question_id, user_id=user.id, answer=answer,
                          sent_at=survey.sent_at(item)))
    db.commit()
    if item is None:
        return  # a changed answer to an earlier question: nothing more to say
    survey.remove(db, user, lambda it: it["s"] == set_id and it["q"] == question_id, out)
    if any(it["s"] == set_id for it in survey.load(user)):
        return  # more of this set is on their phone or on its way
    if _more_to_release(qset):
        if not confirmed:
            reply(db, user, [teams.text_msg(answers.waiting_for_next())], out, provider=outbound.SURVEY)
    else:
        reply(db, user, [teams.text_msg(answers.set_complete(qset.title or ""))], out, provider=outbound.SURVEY)


def save_poll_answer(db: Session, user: User, msg: whatsapp.Inbound, out: Outbox) -> None:
    """A tap on a poll option (caller holds user_lock). Button ids look like q|<set_id>|<question_id>|<option_index>."""
    parts = msg.reply_id.split("|")
    if len(parts) != 4:
        log.info("ignoring poll tap with unknown id")
        return
    _, set_id, question_id, opt_index = parts
    _, question, _ = survey.find_question(db, set_id, question_id)
    if not question:
        return
    if question.get("type") == "multi":
        _tap_multi(db, user, set_id, question_id, question, opt_index, out)
        return
    try:
        answer = question["options"][int(opt_index)]
    except (ValueError, IndexError):
        answer = msg.text or ""
    store_answer(db, user, set_id, question_id, answer[:1000], out)


def _tap_multi(db: Session, user: User, set_id: str, question_id: str, question: dict, opt_index: str, out: Outbox) -> None:
    """A tap on a multiple-answer list: an option row adds or removes that option (kept in the delivery item as
    "sel"), the ✅ Done row saves the picks."""
    options = answers.choice_options(question)
    items = survey.load(user)
    item = survey.find(items, set_id, question_id)
    if item is None or not item["open"]:
        reply(db, user, [teams.text_msg(answers.already_answered())], out, provider=outbound.SURVEY)
        return
    picked = set(item.get("sel", []))
    if opt_index == answers.DONE:
        if not picked:
            reply(db, user, [teams.text_msg(answers.multi_selected([]))], out, provider=outbound.SURVEY)
            return
        chosen = answers.canonical_multi(options, [options[i] for i in picked])
        reply(db, user, [teams.text_msg(answers.multi_saved(chosen))], out, provider=outbound.SURVEY)
        store_answer(db, user, set_id, question_id, chosen, out, confirmed=True)
        return
    if not opt_index.isdigit() or int(opt_index) >= len(options):
        return
    picked ^= {int(opt_index)}
    item["sel"] = sorted(picked)
    survey.save(user, items)
    db.commit()
    reply(db, user, [teams.text_msg(answers.multi_selected([options[i] for i in item["sel"]]))], out,
          provider=outbound.SURVEY)


def _not_an_answer(text: str, is_question: bool) -> bool:
    """Small talk or a question about the event, rather than an answer to a typed question."""
    return is_question or agent.is_small_talk(text)


def _answer_open_question(db: Session, user: User, msg: whatsapp.Inbound, is_question: bool, out: Outbox) -> bool:
    """A typed reply to an open question (the one they swiped to reply to, else the latest sent to them).
    True if it was handled (saved, or they were told how to answer)."""
    item = survey.reply_target(db, user, msg.context_id)
    if item is None or not msg.text:
        return False
    _, q, _ = survey.find_question(db, item["s"], item["q"])
    if not q:
        return False
    typed = msg.text.strip()
    qtype = q.get("type", "poll")
    if qtype == "text":
        if _not_an_answer(typed, is_question) and not msg.context_id:
            return False  # "ok", "thanks", "when is lunch?": answered below; the question stays open
        store_answer(db, user, item["s"], item["q"], typed[:1000], out)
        return True
    options = answers.choice_options(q)
    if qtype == "multi":
        picked = answers.parse_multi(typed, options)
        chosen = answers.canonical_multi(options, picked) if picked else None
        retry = answers.multi_retry(options)
    else:  # single choice: buttons, a list or numbered text, all of which can also be answered by typing
        chosen = answers.parse_single(typed, options)
        retry = answers.single_retry(options)
    if chosen:
        reply(db, user, [teams.text_msg(answers.multi_saved(chosen))], out, provider=outbound.SURVEY)
        store_answer(db, user, item["s"], item["q"], chosen, out, confirmed=True)
        return True
    if _not_an_answer(typed, is_question):
        return False  # a real question while this one is open: answered below; the question stays open
    reply(db, user, [teams.text_msg(retry)], out, provider=outbound.SURVEY)
    return True


def _aware(t: datetime | None) -> datetime | None:
    return t.replace(tzinfo=UTC) if t is not None and t.tzinfo is None else t  # SQLite returns naive datetimes


def _question_is_latest_prompt(db: Session, user: User, msg: whatsapp.Inbound) -> bool:
    """Mid team step (typing a team name / join code) with a question set open too: which did we ask last?
    Their typed reply belongs to that one. A swipe-reply to a question always answers the question."""
    if survey.context_item(db, user, msg.context_id) is not None:
        return True
    asked = _aware(survey.latest_sent_at(user))
    team = _aware(db.scalar(select(Message.created_at).where(
        Message.user_id == user.id, Message.role == "assistant", Message.provider == outbound.TEAM
    ).order_by(Message.id.desc()).limit(1)))
    return asked is not None and (team is None or asked > team)


# ---------- conversation ----------

def _deliver_missed(db: Session, user: User, out: Outbox) -> bool:
    """They messaged us, so their 24-hour window is open: send what didn't reach them before (questions,
    announcements). True if a question was resent: their message can't be an answer to it."""
    announcements.resend_pending(db, user, out)
    return survey.resend_pending(db, user, out)


def _team_flow(db: Session, user: User, msg: whatsapp.Inbound, is_question: bool, out: Outbox) -> bool:
    """Let the team flow handle the message (teams.handle). True if it did."""
    res = teams.handle(db, user, msg.text or "", msg.reply_id, is_question)
    if res is None:
        return False
    db.commit()
    reply(db, user, res.messages, out, provider=outbound.TEAM)
    notify(db, res.notifications, out)
    return True


def _handle_registered(db: Session, user: User, cfg: dict, msg: whatsapp.Inbound, out: Outbox) -> None:
    text = msg.text or ""
    question = agent.is_question(text)

    resent = _deliver_missed(db, user, out)

    # Team formation first (a typed team name / join code must not be taken as an answer), unless the
    # question set is what we asked most recently.
    team_pending = user.awaiting in teams.AWAITING or msg.reply_id.startswith("team|")
    if team_pending and not msg.reply_id and _question_is_latest_prompt(db, user, msg):
        team_pending = False
    if team_pending and _team_flow(db, user, msg, question, out):
        return
    if not resent and not msg.reply_id and _answer_open_question(db, user, msg, question, out):
        return
    if not team_pending and _team_flow(db, user, msg, question, out):
        return

    pending = teams.pending_prompt(db, user)  # e.g. still has to create / join a team
    if msg.text is None and not msg.reply_id:
        reply(db, user, [REPLY_WITH_TEXT] + ([pending] if pending else []), out)
    elif not question and (pending or registration.is_start_message(text, msg.reply_id)):
        # "hi", "ok", "register" ...: show what we're waiting for, or that they're already registered
        if pending:
            reply(db, user, [pending], out, provider=outbound.TEAM)
        elif not resent:
            reply(db, user, [{"type": "text", "text": registration.already_registered_text(db, cfg, user)}], out)
    elif resent and not question:
        return  # they messaged us after a while and got their questions: nothing else to answer
    else:
        reply(db, user, [pending] if pending else [], out, provider=outbound.TEAM, answer=agent.answer(db, user, text))


def _handle_unregistered(db: Session, user: User, msg: whatsapp.Inbound, out: Outbox) -> None:
    tpl = registration.active_template(db)
    cfg = registration.normalize_config(json.loads(tpl.config_json) if tpl else None)
    event = app_settings.event_name(db)
    # Questions are answered from the knowledge base at any point.
    question = bool(msg.text) and not msg.reply_id and agent.is_question(msg.text)

    if not tpl:
        answer = agent.answer(db, user, msg.text) if question else None
        reply(db, user, [{"type": "text", "text": cfg["messages"]["closed"]}], out, answer=answer)
        return

    state = registration.load_state(user, tpl)
    if state is None:
        result = registration.start(cfg, tpl.id, msg.phone, event)
        if question:  # answer first, then the welcome + first question
            user.reg_state_json = json.dumps(result.state)
            db.commit()
            reply(db, user, result.messages, out, answer=agent.answer(db, user, msg.text))
            return
    elif question:
        messages = registration.reprompt(cfg, state)  # answer, then ask the pending question again
        user.reg_state_json = json.dumps(state)
        db.commit()
        reply(db, user, messages, out, answer=agent.answer(db, user, msg.text))
        return
    elif msg.text is None and not msg.reply_id:  # sticker / photo / voice note: ask the question again
        reply(db, user, [REPLY_WITH_TEXT] + registration.reprompt(cfg, state), out)
        user.reg_state_json = json.dumps(state)
        db.commit()
        return
    else:
        result = registration.step(db, cfg, state, msg.text or "", msg.reply_id, user.id)

    if result.confirmed:
        try:
            registration.save_registration(db, user, cfg, result.state)
        except IntegrityError:
            # Someone took the same email / student ID / team name in the last moment.
            db.rollback()
            user = db.get(User, user.id)
            user.reg_state_json = json.dumps(result.state)
            db.commit()
            reply(db, user, [{"type": "text", "text": "Sorry, one of these details was just registered by someone else. Tap ✏️ Edit to change it."}], out)
            return
        db.refresh(user)
        # Registered after the hackathon went live: go straight on to team formation.
        if pending := teams.pending_prompt(db, user):
            result.messages.append(pending)
    else:
        user.reg_state_json = json.dumps(result.state) if result.state else None
        db.commit()
    reply(db, user, result.messages, out)


def _command(db: Session, user: User, text: str, out: Outbox) -> bool:
    """Answer a chat command (commands.py). False = not a command, carry on with the normal flow."""
    state = None
    if not user.is_registered:
        tpl = registration.active_template(db)
        state = registration.load_state(user, tpl) if tpl else None
        if state is None:  # a first message gets the welcome, whatever it says
            return False
    body = commands.reply_for(db, user, text)
    if body is None:
        return False
    messages = [{"type": "text", "text": body}]
    if state is not None:  # ask the pending registration question again
        messages += registration.reprompt(registration.normalize_config(json.loads(tpl.config_json)), state)
        user.reg_state_json = json.dumps(state)
    else:
        _deliver_missed(db, user, out)
    db.commit()
    reply(db, user, messages, out)
    return True


def handle(db: Session, msg: whatsapp.Inbound, out: Outbox) -> User | None:
    """Process one inbound message. Returns the participant (None for a duplicate delivery)."""
    if msg.poll_answer:  # a poll tap from someone we don't know can't be an answer: don't create them
        user = db.scalar(select(User).where(User.phone == msg.phone))
        if user is None:
            log.info("ignoring poll tap from an unknown number")
            return None
    else:
        user = agent.get_or_create_user(db, msg.phone)
    uid = user.id
    db.commit()  # don't hold a pooled connection idle in a transaction while waiting for the lock
    with user_lock(db, uid):
        if msg.message_id and db.scalar(select(Message.id).where(Message.wa_message_id == msg.message_id)):
            return None  # WhatsApp re-delivered a message we already handled
        db.add(Message(user_id=uid, role="user", text=(msg.text or "[non-text message]")[:4000],
                       wa_message_id=msg.message_id or None))
        try:
            db.commit()
        except IntegrityError:  # the same delivery is being processed by another worker
            db.rollback()
            return None
        user = db.get(User, uid)
        db.refresh(user)
        if msg.text and not msg.reply_id and agent.is_question(msg.text):
            out.typing(msg.message_id)  # an LLM answer takes seconds: show that we're on it
        # Poll taps are stored like any message: they're deduplicated the same way and keep the
        # 24-hour window open (outbound.in_service_window).
        if msg.poll_answer:
            if user.is_registered:
                _deliver_missed(db, user, out)
            save_poll_answer(db, user, msg, out)
            return user
        if msg.text and not msg.reply_id and _command(db, user, msg.text, out):
            return user
        if user.is_registered:
            tpl = registration.active_template(db)
            cfg = registration.normalize_config(json.loads(tpl.config_json) if tpl else None)
            _handle_registered(db, user, cfg, msg, out)
        else:
            _handle_unregistered(db, user, msg, out)
    return user


def process_webhook_message(msg: whatsapp.Inbound) -> None:
    """Background task for one webhook message (its own DB session). On an unexpected error the participant
    is told to try again: the message is already marked as handled, so WhatsApp won't deliver it twice."""
    with SessionLocal() as db:
        try:
            handle(db, msg, Outbox())
        except Exception:
            log.exception("failed to process message from %s", whatsapp.mask(msg.phone))
            try:
                whatsapp.send_text(msg.phone, SORRY_TEXT)
            except Exception:  # noqa: BLE001
                log.exception("could not tell %s about the error", whatsapp.mask(msg.phone))


# ---------- delivery reports ----------

STATUS_RANK = {"accepted": 0, "sent": 1, "delivered": 2, "read": 3}


def handle_status(db: Session, st: whatsapp.Status) -> None:
    """Record a WhatsApp delivery report on the outgoing message it belongs to.

    Failures are logged with Meta's error code, e.g. 131047 = the participant's last message was more
    than 24 hours ago, so WhatsApp dropped the message (they must message us first).
    """
    if st.status == "failed":
        log.warning("WhatsApp message to %s failed: %s %s", whatsapp.mask(st.recipient), st.error_code, st.error_title)
    if not st.message_id:
        return
    row = db.scalar(select(Message).where(Message.wa_message_id == st.message_id))
    if row is None or row.wa_status == "failed":
        return
    if st.status == "failed":
        row.wa_status, row.wa_error = "failed", f"{st.error_code}: {st.error_title}"[:500]
    elif STATUS_RANK.get(st.status, -1) > STATUS_RANK.get(row.wa_status or "accepted", 0):
        row.wa_status = st.status  # statuses can arrive out of order: never step back
    else:
        return
    db.commit()
    # A question or announcement WhatsApp dropped (window closed, undeliverable...): send it again when they
    # next message us; an undelivered question would otherwise sit open although they never saw it.
    question, announcement = survey.parse_ref(row.ref), announcements.parse_ref(row.ref)
    if st.status != "failed" or not (question or announcement):
        return
    user = db.get(User, row.user_id)
    if user is None:
        return
    with user_lock(db, user.id):
        db.refresh(user)
        if question:
            survey.mark_resend(user, [question])
        else:
            announcements.keep_pending(user, announcement)
        db.commit()


def process_status(st: whatsapp.Status) -> None:
    """Background task for one delivery report (its own DB session)."""
    with SessionLocal() as db:
        handle_status(db, st)
