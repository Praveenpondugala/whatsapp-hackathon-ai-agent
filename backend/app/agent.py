"""Question answering from the knowledge base (RAG), plus small helpers shared with registration.py.

Registration itself is template-driven (registration.py) and team formation is in teams.py. This module
answers anything the participant asks, at any point: before, during or after registration.

Order of attempts per question:
  1. LLM providers configured in llm.py, given the retrieved document excerpts
  2. no LLM available: reply with the best-matching excerpt if it scores high enough
"""

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import timedelta

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import app_settings, llm, rag, ratelimit
from .config import get_settings
from .db import Message, User

log = logging.getLogger(__name__)

# Short replies that are never a name / team name and never need a knowledge-base answer.
GREETINGS = {"hi", "hello", "hey", "hii", "hiii", "hola", "start", "register", "yo", "namaste", "ok", "okay", "yes", "no"}
THANKS = {"thanks", "thank you", "thankyou", "thx", "ty"}
MAX_STUDENT_ID = 64
MAX_TEAM_NAME = 60
QUESTION_WORDS = {
    "what", "when", "where", "who", "whom", "which", "why", "how", "can", "could", "is", "are",
    "do", "does", "did", "will", "would", "should", "may", "tell", "explain", "list",
}


@dataclass
class Answer:
    text: str
    provider: str  # an LLM provider name or "rules"
    sources: list[str] = field(default_factory=list)


# ---------- helpers (also used by registration.py) ----------

def clean_name(value) -> str | None:
    if not isinstance(value, str):
        return None
    name = " ".join(value.split()).strip(" .,!")
    if not (2 <= len(name) <= 120) or "@" in name or "?" in name or any(ch.isdigit() for ch in name):
        return None
    if name.lower() in GREETINGS:
        return None
    return name


def clean_email(value) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return validate_email(value.strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        return None


def clean_student_id(value) -> str | None:
    """Student IDs are stored without spaces, upper-cased. None if empty or too long."""
    if not isinstance(value, str):
        return None
    sid = re.sub(r"\s+", "", value).upper()
    return sid if 0 < len(sid) <= MAX_STUDENT_ID else None


def clean_team_name(value) -> str | None:
    if not isinstance(value, str):
        return None
    team = " ".join(value.split()).strip(" .,!\"'")
    if not (2 <= len(team) <= MAX_TEAM_NAME) or "@" in team or "?" in team or team.lower() in GREETINGS:
        return None
    return team if re.search(r"[A-Za-z0-9]", team) else None


def is_small_talk(text: str | None) -> bool:
    """A greeting or a thank-you: never an answer to anything."""
    return " ".join((text or "").lower().split()).strip(" .!🙏") in GREETINGS | THANKS


def is_question(text: str | None) -> bool:
    words = (text or "").strip().lower().split()
    # Require several words for keyword questions so names like "Will Smith" aren't treated as questions.
    return "?" in (text or "") or (len(words) >= 4 and words[0] in QUESTION_WORDS)


def get_or_create_user(db: Session, phone: str) -> User:
    user = db.scalar(select(User).where(User.phone == phone))
    if user:
        return user
    user = User(phone=phone)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:  # created concurrently by another request
        db.rollback()
        user = db.scalar(select(User).where(User.phone == phone))
    return user


# ---------- RAG answering ----------

RATE_LIMITED_TEXT = (
    "⏳ You've asked a lot of questions in a short time. Please wait a few minutes and ask again, "
    "or contact the organisers if it's urgent. 🙏"
)


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n].rstrip() + "…"


def _history(db: Session, user: User, text: str) -> list[dict]:
    """Earlier questions and the bot's answers, so follow-up questions make sense, ending with `text`.

    Only question-and-answer turns are included: registration replies (name, email, student ID), poll answers
    and team steps never leave our servers for an LLM provider. Each earlier message is cut short.
    """
    s = get_settings()
    rows = db.scalars(
        select(Message).where(Message.user_id == user.id).order_by(Message.id.desc()).limit(s.history_messages * 3)
    ).all()
    # The message being answered is already saved as their newest message; it is added at the end instead.
    newest_user = next((m.id for m in rows if m.role == "user"), None)
    msgs: list[dict] = []
    for m in reversed(rows):
        if m.id == newest_user:
            continue
        if m.role == "user" and is_question(m.text):
            msgs.append({"role": "user", "content": _clip(m.text, s.history_message_chars)})
        elif m.role == "assistant" and m.provider in llm.PROVIDER_NAMES + ("rules",) and msgs and msgs[-1]["role"] == "user":
            msgs.append({"role": "assistant", "content": _clip(m.text, s.history_message_chars)})
    msgs = msgs[-(max(0, s.history_messages - 1)):] if s.history_messages > 1 else []
    while msgs and msgs[0]["role"] != "user":  # some providers require the conversation to start with the user
        msgs.pop(0)
    if msgs and msgs[-1]["role"] == "user":  # an earlier question that got no answer: don't send two in a row
        msgs.pop()
    return msgs + [{"role": "user", "content": text[:2000]}]




def generate(hits: list, conversation: list[dict], max_chars: int, event: str) -> tuple[Answer | None, str]:
    """Ask the LLM to answer from the given excerpts. Returns (answer or None if every provider failed, prompt)."""
    prompt = rag.answer_prompt(hits, event, max_chars)
    result = llm.chat_json([{"role": "system", "content": prompt}, *conversation])
    if result is None or not result.data["reply"].strip():
        return None, prompt
    reply = rag.finalize_answer(result.data["reply"], max_chars)
    return Answer(reply, result.provider, rag.cited_sources(result.data, hits)), prompt


def answer(db: Session, user: User, text: str) -> Answer:
    """Answer the participant's latest message from the knowledge base (caller holds their user_lock)."""
    s = get_settings()
    window = timedelta(minutes=s.llm_window_minutes)
    if not ratelimit.allow(db, f"llm:{user.id}", s.llm_questions_per_window, window):
        log.info("participant #%s hit the question limit; not calling the LLM", user.id)
        return Answer(RATE_LIMITED_TEXT, "rules")
    db.commit()
    hits = rag.search(db, text)
    params = rag.get_params(db)
    max_chars = params["answer_max_chars"]
    conversation = _history(db, user, text)
    event = app_settings.event_name(db)
    # The LLM call can take seconds: end the transaction so its DB connection goes back to the pool
    # instead of sitting idle (with many questions at once the pool would otherwise run dry).
    db.commit()
    generated, _ = generate(hits, conversation, max_chars, event)
    if generated:
        return generated

    # No LLM: reply with the best excerpt if it's a strong match, with the question's key words in bold.
    best = hits[0] if hits and hits[0].score >= params["rag_rules_min_score"] else None
    if best:
        head = f"📄 {best.document}:\n"
        body = rag.finalize_answer(rag.highlight_terms(" ".join(best.text.split()), text), max(60, max_chars - len(head)))
        return Answer(head + body, "rules", [best.document])
    return Answer("Sorry, I don't have an answer to that right now. Please contact the organisers. 🙏", "rules")


def sources_json(sources: list[str]) -> str | None:
    return json.dumps(sources) if sources else None
