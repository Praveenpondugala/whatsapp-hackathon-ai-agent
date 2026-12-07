"""Template-driven WhatsApp registration.

A registration template (admin-editable JSON, see DEFAULT_CONFIG) lists the questions for the person who
scans the QR (the team leader), an optional team section (team name + questions asked for every
teammate), and every message the bot sends.

The conversation is a small state machine stored as JSON on the user row (users.reg_state_json):

    ask        -> questions are asked one at a time from state["queue"]
    summary    -> all answers shown, buttons: Confirm / Edit / Cancel
    edit_pick  -> list of things to change
    member_pick-> fields of one teammate (+ remove teammate)

Nothing is written to users / teams until the candidate taps Confirm, and every unique value
(email, student ID, team name) is checked again at that moment.

`step()` is pure with respect to the database except for read-only duplicate checks, so the admin
preview can run the exact same code without saving anything.
"""

import copy
import hashlib
import json
import logging
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import app_settings, whatsapp
from .agent import MAX_TEAM_NAME, clean_email, clean_name, clean_student_id
from .db import RegistrationTemplate, Team, TeamMember, User, utcnow
from .teams import find_by_name, new_join_code

log = logging.getLogger(__name__)

STATE_TTL = timedelta(hours=24)  # unconfirmed answers are dropped after this (matches WhatsApp's window)
START_WORDS = {"hi", "hello", "hey", "hii", "start", "register", "registration", "join"}

FIELDS = ("name", "email", "student_id", "phone", "custom")
TYPES = ("text", "email", "number", "phone", "choice")
MAX_TEXT_ANSWER = 500  # free-text answers without their own max_len

DEFAULT_CONFIG: dict = {
    "questions": [
        {"id": "name", "title": "Name", "label": "What's your full name?", "field": "name", "type": "text", "required": True},
        {"id": "email", "title": "Email", "label": "What's your email address?", "field": "email", "type": "email", "required": True},
        {"id": "student_id", "title": "Student ID", "label": "What's your student ID?", "field": "student_id", "type": "text", "required": True},
        {"id": "phone", "title": "Phone", "label": "What's your phone number?", "field": "phone", "type": "phone", "required": True, "autofill": True},
    ],
    # Teams are formed after the hackathon goes live (create / join with a code, see teams.py), so the
    # registration template doesn't ask for a team by default. Admins can still enable this section.
    "team": {
        "enabled": False,
        "name_question": "What's your team name?",
        "count_question": "How many teammates do you have (not counting you)?",
        "min_members": 2,
        "max_members": 3,
        "member_questions": [
            {"id": "name", "title": "Name", "label": "Teammate {n}: what's their full name?", "field": "name", "type": "text", "required": True},
            {"id": "email", "title": "Email", "label": "Teammate {n}: what's their email?", "field": "email", "type": "email", "required": True},
            {"id": "student_id", "title": "Student ID", "label": "Teammate {n}: what's their student ID?", "field": "student_id", "type": "text", "required": True},
        ],
    },
    "allow_edit": True,
    "messages": {
        "welcome": "Hi! 👋 Welcome to the {event} registration. I'll ask you a few quick questions.",
        "already_registered": "You're already registered as *{name}*{team}. No need to register again. ✅",
        "closed": "Registration isn't open right now. Please check back later. 🙏",
        "summary_intro": "Please check your details:",
        "summary_question": "Is everything correct?",
        "confirmed": (
            "🎉 Thanks for registering for {event}! We'll message you here when the hackathon goes live "
            "so you can create or join a team. Meanwhile, feel free to ask me anything about the event."
        ),
        "cancelled": "Registration cancelled. Scan the QR code again to start over.",
        "confirm_button": "✅ Confirm",
        "edit_button": "✏️ Edit",
        "cancel_button": "❌ Cancel",
    },
}


# ---------- template config ----------

def normalize_config(cfg: dict | None) -> dict:
    """Fill in anything missing from an admin-supplied config so the engine can rely on every key."""
    base = copy.deepcopy(DEFAULT_CONFIG)
    cfg = cfg or {}
    out = {
        "questions": cfg.get("questions") if isinstance(cfg.get("questions"), list) else base["questions"],
        "team": {**base["team"], **(cfg.get("team") or {})},
        "allow_edit": bool(cfg.get("allow_edit", True)),
        "messages": {**base["messages"], **(cfg.get("messages") or {})},
    }
    t = out["team"]
    t["min_members"] = max(0, int(t.get("min_members") or 0))
    t["max_members"] = max(t["min_members"], int(t.get("max_members") or 0))
    if not isinstance(t.get("member_questions"), list):
        t["member_questions"] = base["team"]["member_questions"]
    return out


def validate_config(cfg: dict) -> list[str]:
    """Problems that would break the conversation; shown to the admin when saving."""
    errors = []
    for where, qs in (("Candidate", cfg["questions"]), ("Teammate", cfg["team"]["member_questions"])):
        ids = [q.get("id") for q in qs]
        if len(ids) != len(set(ids)):
            errors.append(f"{where} questions have duplicate ids.")
        for i, q in enumerate(qs, 1):
            if not str(q.get("id") or "").strip() or "|" in str(q.get("id")) or ":" in str(q.get("id")):
                errors.append(f"{where} question {i} needs an id without '|' or ':'.")
            if not str(q.get("label") or "").strip():
                errors.append(f"{where} question {i} has no wording.")
            if q.get("field") not in FIELDS:
                errors.append(f"{where} question {i} has an unknown field.")
            if q.get("type") not in TYPES:
                errors.append(f"{where} question {i} has an unknown answer type.")
            if q.get("type") == "choice" and len([o for o in q.get("options") or [] if str(o).strip()]) < 2:
                errors.append(f"{where} question {i} is a choice and needs at least 2 options.")
            if q.get("pattern"):
                try:
                    re.compile(q["pattern"])
                except re.error:
                    errors.append(f"{where} question {i} has an invalid pattern.")
    if not any(q.get("field") == "name" for q in cfg["questions"]):
        errors.append("Candidate questions must include one that saves the name.")
    if cfg["team"]["enabled"] and cfg["team"]["max_members"] > 9:
        errors.append("A team can have at most 9 teammates besides the leader.")
    return errors


def active_template(db: Session) -> RegistrationTemplate | None:
    return db.scalar(select(RegistrationTemplate).where(RegistrationTemplate.is_active.is_(True)).limit(1))


# ---------- outgoing message helpers ----------
# Messages are plain dicts; whatsapp.send_message() turns them into Cloud API calls and the
# admin preview renders them directly.

def _text(body: str) -> dict:
    return {"type": "text", "text": body}


def _choose(body: str, options: list[tuple[str, str, str]], state: dict, button: str = "Choose") -> dict:
    """Ask the user to pick one option: buttons (<=3), list (<=10) or numbered text (more).

    options are (id, title, description). They are remembered in the state so a typed number or
    title works as well as a tap.
    """
    state["options"] = [[o[0], o[1]] for o in options]
    # Titles are cut to WhatsApp's limits (and kept distinct) when the message is sent (whatsapp._interactive).
    if len(options) <= whatsapp.MAX_BUTTONS:
        return {"type": "buttons", "text": body, "buttons": [{"id": i, "title": t} for i, t, _ in options]}
    if len(options) <= whatsapp.MAX_ROWS:
        return {
            "type": "list",
            "text": body,
            "button": button,
            "rows": [{"id": i, "title": t, "description": d or ""} for i, t, d in options],
        }
    lines = [body, ""] + [f"{n}. {t}" + (f" ({d})" if d else "") for n, (_, t, d) in enumerate(options, 1)]
    lines.append("\nReply with the number.")
    return _text("\n".join(lines))


def _fill(template: str, **values) -> str:
    out = template
    for k, v in values.items():
        out = out.replace("{" + k + "}", str(v))
    return out


# ---------- state helpers ----------

def _q_by_id(questions: list[dict], qid: str) -> dict | None:
    return next((q for q in questions if q["id"] == qid), None)


def _question_for(cfg: dict, key: str) -> dict | None:
    if key.startswith("q:"):
        return _q_by_id(cfg["questions"], key[2:])
    if key.startswith("m:"):
        _, _, qid = key.split(":", 2)
        return _q_by_id(cfg["team"]["member_questions"], qid)
    return None


def _member_keys(cfg: dict, i: int) -> list[str]:
    return [f"m:{i}:{q['id']}" for q in cfg["team"]["member_questions"]]


def config_version(cfg: dict) -> str:
    """Changes whenever the template's questions or messages change."""
    return hashlib.sha1(json.dumps(cfg, sort_keys=True).encode()).hexdigest()[:12]


def _new_state(cfg: dict, template_id: int | None, phone: str | None) -> dict:
    answers = {}
    queue = []
    for q in cfg["questions"]:
        if q.get("autofill") and q["field"] == "phone" and phone:
            answers[q["id"]] = "+" + phone.lstrip("+")
        else:
            queue.append(f"q:{q['id']}")
    t = cfg["team"]
    members: list[dict] = []
    if t["enabled"]:
        queue.append("team")
        if t["min_members"] == t["max_members"]:
            members = [{} for _ in range(t["min_members"])]
            for i in range(len(members)):
                queue += _member_keys(cfg, i)
        else:
            queue.append("count")
    return {
        "tpl": template_id,
        "phase": "ask",
        "mode": "flow",
        "queue": queue,
        "history": [],
        "current": None,
        "answers": answers,
        "team_name": None,
        "members": members,
        "options": [],
        "ts": utcnow().isoformat(),
        "ver": config_version(cfg),
    }


def _value(state: dict, key: str):
    if key.startswith("q:"):
        return state["answers"].get(key[2:])
    if key == "team":
        return state["team_name"]
    if key == "count":
        return len(state["members"])
    if key.startswith("m:"):
        _, i, qid = key.split(":", 2)
        i = int(i)
        return state["members"][i].get(qid) if i < len(state["members"]) else None
    return None


# ---------- asking ----------

def _ask(cfg: dict, state: dict, key: str) -> list[dict]:
    state["phase"] = "ask"
    state["current"] = key
    state["options"] = []
    t = cfg["team"]
    if key == "team":
        return [_text(t["name_question"])]
    if key == "count":
        lo, hi = t["min_members"], t["max_members"]
        opts = [(f"reg|n|{n}", str(n), "") for n in range(lo, hi + 1)]
        return [_choose(t["count_question"], opts, state, button="Choose number")]
    q = _question_for(cfg, key)
    n = int(key.split(":")[1]) + 1 if key.startswith("m:") else ""
    body = _fill(q["label"], n=n)
    if not q.get("required", True):
        body += "\n_(Reply *skip* to leave this empty.)_"
    if q["type"] == "choice":
        opts = [(f"reg|o|{i}", str(o), "") for i, o in enumerate(o for o in q.get("options") or [] if str(o).strip())]
        return [_choose(body, opts, state)]
    return [_text(body)]


def _next(cfg: dict, state: dict) -> list[dict]:
    if state["queue"]:
        return _ask(cfg, state, state["queue"].pop(0))
    return _summary(cfg, state)


# ---------- validation ----------

def _taken(db: Session, field: str, value: str, user_id: int | None) -> bool:
    """Is this email / student ID already used by another candidate or any saved teammate?"""
    col_user = User.email if field == "email" else User.student_id
    col_member = TeamMember.email if field == "email" else TeamMember.student_id
    q = select(User.id).where(func.lower(col_user) == value.lower())
    if user_id is not None:
        q = q.where(User.id != user_id)
    if db.scalar(q.limit(1)):
        return True
    return db.scalar(select(TeamMember.id).where(func.lower(col_member) == value.lower()).limit(1)) is not None


def _used_in_this_registration(cfg: dict, state: dict, key: str, field: str, value: str) -> bool:
    """Same email / student ID entered twice within one registration (leader + teammates)."""
    for q in cfg["questions"]:
        k = f"q:{q['id']}"
        if k != key and q["field"] == field and str(state["answers"].get(q["id"]) or "").lower() == value.lower():
            return True
    for i, m in enumerate(state["members"]):
        for q in cfg["team"]["member_questions"]:
            k = f"m:{i}:{q['id']}"
            if k != key and q["field"] == field and str(m.get(q["id"]) or "").lower() == value.lower():
                return True
    return False


NAME_PREFIX = re.compile(r"^\s*(my name is|my name's|i am|i'm|this is|name\s*[:\-])\s*", re.I)


def _validate(db: Session, cfg: dict, state: dict, key: str, raw: str, user_id: int | None) -> tuple[str | None, str | None]:
    """Returns (clean_value, error). clean_value "" means an optional question was skipped."""
    raw = (raw or "").strip()
    if key == "team":
        name = " ".join(raw.split())
        if not (2 <= len(name) <= MAX_TEAM_NAME):
            return None, f"Please send a team name between 2 and {MAX_TEAM_NAME} characters."
        if find_by_name(db, name):
            return None, f"Team name *{name}* already exists. Please choose another."
        return name, None

    if key == "count":
        lo, hi = cfg["team"]["min_members"], cfg["team"]["max_members"]
        if raw.isdigit() and lo <= int(raw) <= hi:
            return raw, None
        return None, f"Please choose a number from {lo} to {hi}."

    q = _question_for(cfg, key)
    if q is None:  # the template changed under this conversation (step() restarts it)
        return None, "Something changed in the registration form. Please send *restart*."
    if not raw or (raw.lower() == "skip" and not q.get("required", True)):
        if q.get("required", True):
            return None, "This one is required. Please send an answer."
        return "", None

    field, typ = q["field"], q["type"]
    value = raw
    if field == "name":
        value = clean_name(NAME_PREFIX.sub("", raw))
        if not value:
            return None, "That doesn't look like a name. Please send the full name (letters only)."
    elif typ == "email" or field == "email":
        value = clean_email(raw)
        if not value:
            return None, f"*{raw}* doesn't look like a valid email address. Please check it and send again."
    elif typ == "phone" or field == "phone":
        digits = re.sub(r"\D", "", raw)
        if not (8 <= len(digits) <= 15):
            return None, "Please send a valid phone number with country code, e.g. +91 98765 43210."
        value = "+" + digits
    elif typ == "number":
        if not re.fullmatch(r"-?\d+(\.\d+)?", raw):
            return None, "Please send a number."
    elif typ == "choice":
        opts = [str(o) for o in q.get("options") or [] if str(o).strip()]
        match = next((o for o in opts if o.lower() == raw.lower()), None)
        if not match:
            return None, "Please pick one of the options."
        value = match

    if field == "student_id":
        value = clean_student_id(raw)
        if not value:
            return None, "That student ID is too long. Please check it and send again."

    if typ in ("text", "number") and field not in ("name",):
        if q.get("min_len") and len(value) < int(q["min_len"]):
            return None, f"Please send at least {q['min_len']} characters."
        limit = int(q.get("max_len") or MAX_TEXT_ANSWER)
        if len(value) > limit:
            return None, f"Please keep it under {limit} characters."
    if q.get("pattern") and not re.fullmatch(q["pattern"], value, re.I):
        return None, q.get("pattern_error") or "That doesn't match the expected format. Please check and send again."

    if field in ("email", "student_id"):
        label = "email" if field == "email" else "student ID"
        if _used_in_this_registration(cfg, state, key, field, value):
            return None, f"This {label} is already used by someone else in this registration. Each person needs their own."
        if _taken(db, field, value, user_id):
            return None, f"This {label} is already registered. Please check it, or contact the organisers if this is a mistake."
    return value, None


def _store(cfg: dict, state: dict, key: str, value: str) -> list[str]:
    """Save an answer. Returns keys that must be asked next because of it (new teammates)."""
    if key.startswith("q:"):
        state["answers"][key[2:]] = value
    elif key == "team":
        state["team_name"] = value
    elif key.startswith("m:"):
        _, i, qid = key.split(":", 2)
        state["members"][int(i)][qid] = value
    elif key == "count":
        n = int(value)
        old = len(state["members"])
        state["members"] = state["members"][:n] + [{} for _ in range(max(0, n - old))]
        # Fewer teammates than before (e.g. after "back"): forget questions about the removed ones.
        state["queue"] = [k for k in state["queue"] if not (k.startswith("m:") and int(k.split(":")[1]) >= n)]
        state["history"] = [k for k in state["history"] if not (k.startswith("m:") and int(k.split(":")[1]) >= n)]
        return [k for i in range(old, n) for k in _member_keys(cfg, i)]
    return []


# ---------- summary & editing ----------

def _show(v) -> str:
    return str(v) if v not in (None, "") else "—"


def _summary_text(cfg: dict, state: dict) -> str:
    lines = [cfg["messages"]["summary_intro"], ""]
    for q in cfg["questions"]:
        lines.append(f"*{q.get('title') or q['id']}:* {_show(state['answers'].get(q['id']))}")
    if cfg["team"]["enabled"]:
        lines += ["", f"*Team name:* {_show(state['team_name'])}"]
        for i, m in enumerate(state["members"]):
            parts = " · ".join(_show(m.get(q["id"])) for q in cfg["team"]["member_questions"])
            lines.append(f"*Teammate {i + 1}:* {parts}")
    return "\n".join(lines)


def _summary(cfg: dict, state: dict) -> list[dict]:
    state["phase"] = "summary"
    state["mode"] = "flow"
    state["current"] = None
    msgs = cfg["messages"]
    opts = [("reg|confirm", msgs["confirm_button"], "")]
    if cfg["allow_edit"]:
        opts.append(("reg|edit", msgs["edit_button"], ""))
    opts.append(("reg|cancel", msgs["cancel_button"], ""))
    return [_text(_summary_text(cfg, state)), _choose(msgs["summary_question"], opts, state)]


def _edit_menu(cfg: dict, state: dict) -> list[dict]:
    state["phase"] = "edit_pick"
    opts = [(f"reg|e|q:{q['id']}", q.get("title") or q["id"], _show(state["answers"].get(q["id"]))) for q in cfg["questions"]]
    t = cfg["team"]
    if t["enabled"]:
        opts.append(("reg|e|team", "Team name", _show(state["team_name"])))
        first = t["member_questions"][0]["id"] if t["member_questions"] else None
        for i, m in enumerate(state["members"]):
            opts.append((f"reg|e|member:{i}", f"Teammate {i + 1}", _show(m.get(first)) if first else ""))
        if len(state["members"]) < t["max_members"]:
            opts.append(("reg|e|add", "➕ Add teammate", ""))
    opts.append(("reg|e|done", "↩ Back to summary", ""))
    return [_choose("What would you like to change?", opts, state, button="Choose")]


def _member_menu(cfg: dict, state: dict, i: int) -> list[dict]:
    state["phase"] = "member_pick"
    m = state["members"][i]
    opts = [
        (f"reg|e|m:{i}:{q['id']}", q.get("title") or q["id"], _show(m.get(q["id"])))
        for q in cfg["team"]["member_questions"]
    ]
    if len(state["members"]) > cfg["team"]["min_members"]:
        opts.append((f"reg|e|rm:{i}", "🗑 Remove teammate", ""))
    opts.append(("reg|e|menu", "↩ Back", ""))
    return [_choose(f"Teammate {i + 1}: what do you want to change?", opts, state)]


# ---------- input matching ----------

def _picked(state: dict, text: str, reply_id: str) -> str | None:
    """Map a tap, a typed number or a typed option title to an option id."""
    opts = state.get("options") or []
    if reply_id and any(o[0] == reply_id for o in opts):
        return reply_id
    t = (text or "").strip().lower()
    if t.isdigit() and 1 <= int(t) <= len(opts):
        # Count questions show numbers as titles, so prefer a title match first.
        by_title = next((o[0] for o in opts if o[1].lower() == t), None)
        return by_title or opts[int(t) - 1][0]
    return next((o[0] for o in opts if o[1].lower() == t or re.sub(r"[^\w ]", "", o[1]).strip().lower() == t), None)


# ---------- main entry ----------

class Result:
    def __init__(self, messages: list[dict], state: dict | None, confirmed: bool = False):
        self.messages = messages
        self.state = state  # None = conversation finished / cancelled
        self.confirmed = confirmed


def start(cfg: dict, template_id: int | None, phone: str | None, event: str) -> Result:
    state = _new_state(cfg, template_id, phone)
    msgs = [_text(_fill(cfg["messages"]["welcome"], event=event))]
    return Result(msgs + _next(cfg, state), state)


def step(db: Session, cfg: dict, state: dict, text: str, reply_id: str = "", user_id: int | None = None) -> Result:
    """Advance the conversation by one inbound message."""
    event = app_settings.event_name(db)
    state["ts"] = utcnow().isoformat()
    t = (text or "").strip()
    low = t.lower()

    if low == "cancel" or reply_id == "reg|cancel":
        return Result([_text(cfg["messages"]["cancelled"])], None)
    if low in ("restart", "start over"):
        return _restart(cfg, state, event)

    phase = state["phase"]

    if phase == "summary":
        pick = _picked(state, t, reply_id) or {"yes": "reg|confirm", "confirm": "reg|confirm", "edit": "reg|edit"}.get(low)
        if low.startswith("edit") or low.startswith("change"):
            pick = "reg|edit"
        if pick == "reg|confirm":
            problem = _recheck(db, cfg, state, user_id)
            if problem:
                key, err = problem
                state["mode"] = "edit"
                return Result([_text(err)] + _ask(cfg, state, key), state)
            return Result([_text(_fill(cfg["messages"]["confirmed"], event=event))], state, confirmed=True)
        if pick == "reg|edit" and cfg["allow_edit"]:
            return Result(_edit_menu(cfg, state), state)
        return Result([_text("Please tap one of the buttons below.")] + _summary(cfg, state)[1:], state)

    if phase in ("edit_pick", "member_pick"):
        pick = _picked(state, t, reply_id)
        if not pick:
            return Result([_text("Please choose one of the options.")] + _edit_menu(cfg, state), state)
        action = pick.removeprefix("reg|e|")
        if action == "done":
            return Result(_summary(cfg, state), state)
        if action == "menu":
            return Result(_edit_menu(cfg, state), state)
        if action.startswith("member:"):
            return Result(_member_menu(cfg, state, int(action.split(":")[1])), state)
        if action == "add":
            state["members"].append({})
            state["mode"] = "edit"
            state["queue"] = _member_keys(cfg, len(state["members"]) - 1)
            return Result(_next(cfg, state), state)
        if action.startswith("rm:"):
            del state["members"][int(action.split(":")[1])]
            return Result([_text("Teammate removed.")] + _summary(cfg, state), state)
        state["mode"] = "edit"
        state["queue"] = []
        return Result(_ask(cfg, state, action), state)

    # phase == "ask"
    key = state["current"]
    if key and key.startswith(("q:", "m:")) and _question_for(cfg, key) is None:
        return _restart(cfg, state, event)
    if low == "back" and state["mode"] == "flow" and state["history"]:
        state["queue"].insert(0, key)
        return Result(_ask(cfg, state, state["history"].pop()), state)

    q = _question_for(cfg, key) if key else None
    raw = t
    if key == "count" or (q and q["type"] == "choice"):
        pick = _picked(state, t, reply_id)
        if pick:
            raw = next(o[1] for o in state["options"] if o[0] == pick)
    value, err = _validate(db, cfg, state, key, raw, user_id)
    if err:
        return Result([_text(err)] + _ask(cfg, state, key), state)
    state["queue"] = _store(cfg, state, key, value) + state["queue"]
    if state["mode"] == "flow":
        state["history"].append(key)
    return Result(_next(cfg, state), state)


def reprompt(cfg: dict, state: dict) -> list[dict]:
    """Repeat whatever the conversation is waiting for (used after answering a side question)."""
    phase = state.get("phase")
    if phase == "summary":
        return _summary(cfg, state)
    if phase in ("edit_pick", "member_pick"):
        return _edit_menu(cfg, state)
    if state.get("current"):
        return _ask(cfg, state, state["current"])
    return _next(cfg, state)


def _restart(cfg: dict, state: dict, event: str) -> Result:
    phone = next(
        (state["answers"].get(q["id"]) for q in cfg["questions"] if q.get("autofill") and q["field"] == "phone"), None
    )
    return start(cfg, state.get("tpl"), phone, event)


def _recheck(db: Session, cfg: dict, state: dict, user_id: int | None) -> tuple[str, str] | None:
    """Re-validate every unique value right before saving (someone may have taken it meanwhile)."""
    keys = [f"q:{q['id']}" for q in cfg["questions"]]
    if cfg["team"]["enabled"]:
        keys.append("team")
        keys += [k for i in range(len(state["members"])) for k in _member_keys(cfg, i)]
    for key in keys:
        val = _value(state, key)
        q = _question_for(cfg, key)
        if val in (None, "") and not (q and not q.get("required", True)):
            return key, "One answer is missing."
        if key == "team" or (q and q["field"] in ("email", "student_id")):
            if val in (None, ""):
                continue
            _, err = _validate(db, cfg, state, key, str(val), user_id)
            if err:
                return key, err
    return None


# ---------- saving ----------

def save_registration(db: Session, user: User, cfg: dict, state: dict) -> None:
    """Write a confirmed registration: the leader's details on their user row, plus team and teammates."""
    extra = {}
    for q in cfg["questions"]:
        v = state["answers"].get(q["id"]) or None
        if q["field"] == "custom":
            extra[q.get("title") or q["id"]] = v
        elif q["field"] == "phone":
            if v and v.lstrip("+") != user.phone.lstrip("+"):
                extra["Contact phone"] = v
        else:
            setattr(user, q["field"], v)
    user.extra_json = json.dumps(extra) if extra else None
    user.registered_at = utcnow()
    user.reg_state_json = None
    if cfg["team"]["enabled"] and state["team_name"]:
        team = Team(name=state["team_name"], join_code=new_join_code(db, state["team_name"]))
        db.add(team)
        db.flush()
        user.team_id = team.id
        user.is_leader = True
        for m in state["members"]:
            row = TeamMember(team_id=team.id, name="")
            mextra = {}
            for q in cfg["team"]["member_questions"]:
                v = m.get(q["id"]) or None
                if q["field"] == "custom":
                    mextra[q.get("title") or q["id"]] = v
                else:
                    setattr(row, q["field"], v)
            row.name = row.name or "—"
            row.extra_json = json.dumps(mextra) if mextra else None
            db.add(row)
    db.commit()


def already_registered_text(db: Session, cfg: dict, user: User) -> str:
    team = db.get(Team, user.team_id) if user.team_id else None
    return _fill(cfg["messages"]["already_registered"], name=user.name or "you", team=f" (Team *{team.name}*)" if team else "")


def load_state(user: User, template: RegistrationTemplate) -> dict | None:
    if not user.reg_state_json:
        return None
    state = json.loads(user.reg_state_json)
    ts = datetime.fromisoformat(state.get("ts")) if state.get("ts") else None
    if ts and ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    cfg = normalize_config(json.loads(template.config_json))
    if state.get("tpl") != template.id or state.get("ver") != config_version(cfg) or not ts or utcnow() - ts > STATE_TTL:
        return None  # another template, the template was edited, or the answers expired: start over
    return state


def is_start_message(text: str | None, reply_id: str) -> bool:
    t = (text or "").strip().lower()
    return bool(reply_id.startswith("reg|") or "regist" in t or t in START_WORDS)
