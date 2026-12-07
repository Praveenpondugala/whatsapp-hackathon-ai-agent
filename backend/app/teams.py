"""Team formation, which starts when an admin puts the hackathon live.

Phase 1 (registration.py): each participant registers individually (name, email, student ID).
Phase 2 (this module): the admin taps "Go live" in the dashboard. Every registered participant without a
team gets "Are you creating a new team or joining an existing team?" with two buttons:
  * Create new team -> team name -> the team gets a join code, the creator is the leader
  * Join a team     -> join code from the leader -> added to that team (the leader is notified)

Registered participants can send "my team" to see their team or "leave team" to leave it (not while an admin has locked it).
Problem statements (problem_mode): assigned by an admin, picked by the team leader from the list ("problem"),
proposed by the team (title + description, approved by an admin), or picked or proposed.
Team size limits are editable in the dashboard (stored in app_settings).
"""

import re
import secrets
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import app_settings, ratelimit, settings_store, whatsapp
from .agent import clean_team_name
from .config import get_settings
from .db import ProblemStatement, Team, TeamMember, User, utcnow

SETTING_KEYS = ("team_min_members", "team_max_members")
LOCK_ALL_KEY = "teams_locked"  # bool: admin locked every team, participants can't create / join / leave
LIVE_KEY = "hackathon_live"  # {"live": bool, "since": iso, "message": str}
PROBLEM_CHOICE_KEY = "problem_choice_open"  # older bool setting, read when problem_mode was never saved
PROBLEM_MODE_KEY = "problem_mode"
ADMIN_ASSIGNS, LEADER_PICKS, TEAM_PROPOSES, PICK_OR_PROPOSE = "admin", "pick", "propose", "pick_or_propose"
PROBLEM_MODES = (ADMIN_ASSIGNS, LEADER_PICKS, TEAM_PROPOSES, PICK_OR_PROPOSE)
OPEN, PROPOSED = "open", "proposed"  # problem_statements.status
SOURCE_ADMIN, SOURCE_LEADER = "admin", "leader"  # teams.problem_source
DEFAULT_LIVE_MESSAGE = (
    "🚀 *{event} is live!*\n\n"
    "Are you creating a new team or joining an existing team? 🏆 Tap a button below 👇"
)
# Older teams have 4-digit codes; new ones get 6 digits so they can't be guessed (see JOIN_FAILURE_TEXT).
CODE_RE = re.compile(r"^([A-Z]{1,3})[\s\-]?(\d{4}|\d{6})$")
CODE_DIGITS = 6
EXAMPLE_CODE = "CC-482193"  # shown to participants as the format to send

CREATE_ID, JOIN_ID = "team|create", "team|join"
PROBLEM_PREFIX = "team|problem|"  # reply id of a problem statement row: team|problem|<id>
PROPOSE_ID = PROBLEM_PREFIX + "new"  # the "propose our own" row
PROBLEM_STEPS = ("problem", "problem_title", "problem_desc")  # choosing, then a proposal's title and description
AWAITING = ("team_name", "join_code", *PROBLEM_STEPS)  # users.awaiting values of the team flow
TEAM_BUTTONS = [{"id": CREATE_ID, "title": "Create new team"}, {"id": JOIN_ID, "title": "Join a team"}]
CREATE_WORDS = {"1", "create", "create new team", "create team", "create a team", "new team", "new"}
JOIN_WORDS = {"2", "join", "join a team", "join team", "join existing team", "join an existing team", "existing"}
MY_TEAM_WORDS = {"my team", "team", "team info", "team details", "team status", "show team", "show my team"}
CANCEL_WORDS = {"cancel", "back", "go back", "stop"}
LEAVE_WORDS = {"leave team", "leave my team", "leave the team", "exit team", "quit team"}
PROBLEM_WORDS = {"problem", "problem statement", "problem statements", "my problem", "choose problem", "change problem"}
PROPOSE_WORDS = {"propose", "propose our own", "our own", "own idea"}
SKIP_WORDS = {"skip", "no", "none"}
LATER_TEXT = "Send *cancel* to decide later."
TITLE_PROMPT = "✍️ Send a short *title* for your team's own problem statement.\n" + LATER_TEXT
DESC_PROMPT = "📝 Now describe it in a few lines: the problem, who has it, and your idea. Send *skip* to leave it out."


def text_msg(body: str) -> dict:
    return {"type": "text", "text": body}


def buttons_msg(body: str) -> dict:
    return {"type": "buttons", "text": body, "buttons": TEAM_BUTTONS}


@dataclass
class FlowResult:
    messages: list[dict]
    notifications: list[tuple[str, str]] = field(default_factory=list)  # (phone, text) for teammates


# ---------- settings (editable from the admin UI) ----------

def default_settings() -> dict:
    s = get_settings()
    return {k: getattr(s, k) for k in SETTING_KEYS}


def get_team_settings(db: Session) -> dict:
    return settings_store.load(db, default_settings())


def save_team_settings(db: Session, values: dict) -> dict:
    settings_store.save(db, values, allowed=set(SETTING_KEYS))
    return get_team_settings(db)


def reset_team_settings(db: Session) -> dict:
    settings_store.reset(db, SETTING_KEYS)
    return get_team_settings(db)


def get_live(db: Session) -> dict:
    state = settings_store.get_one(db, LIVE_KEY) or {}
    return {
        "live": bool(state.get("live")),
        "since": state.get("since"),
        "message": state.get("message") or DEFAULT_LIVE_MESSAGE,
    }


def set_live(db: Session, live: bool, message: str | None = None) -> dict:
    state = get_live(db)
    if live and not state["live"]:
        state["since"] = utcnow().isoformat()
    state["live"] = live
    if message is not None:
        state["message"] = message.strip() or DEFAULT_LIVE_MESSAGE
    settings_store.save(db, {LIVE_KEY: state})
    return state


def all_locked(db: Session) -> bool:
    return bool(settings_store.get_one(db, LOCK_ALL_KEY))


def set_all_locked(db: Session, locked: bool) -> None:
    settings_store.save(db, {LOCK_ALL_KEY: locked})


def is_locked(db: Session, team: Team) -> bool:
    return team.locked or all_locked(db)


JOIN_FAILURE_TEXT = (
    "🔑 Several join codes you sent didn't match any team, so joining is paused for a while. "
    "Please check the exact code with your team leader and try again later, or contact the organisers."
)
LOCKED_ALL_TEXT ="🔒 Teams are locked by the organisers, so teams can't be created, joined or left right now. Please contact them if you need a change."


def problem_mode(db: Session) -> str:
    mode = settings_store.get_one(db, PROBLEM_MODE_KEY, None)
    if mode in PROBLEM_MODES:
        return mode
    return LEADER_PICKS if settings_store.get_one(db, PROBLEM_CHOICE_KEY, True) else ADMIN_ASSIGNS


def set_problem_mode(db: Session, mode: str) -> None:
    settings_store.save(db, {PROBLEM_MODE_KEY: mode})


def can_pick(mode: str) -> bool:
    return mode in (LEADER_PICKS, PICK_OR_PROPOSE)


def can_propose(mode: str) -> bool:
    return mode in (TEAM_PROPOSES, PICK_OR_PROPOSE)


def live_message(db: Session) -> str:
    return get_live(db)["message"].replace("{event}", app_settings.event_name(db))


# ---------- helpers ----------

def name_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def find_by_name(db: Session, name: str, exclude_id: int | None = None) -> Team | None:
    """Team names are unique ignoring case, spaces and punctuation ("Code-Crafters" == "code crafters")."""
    key = name_key(name)
    return next((t for t in db.scalars(select(Team)) if name_key(t.name) == key and t.id != exclude_id), None)


def normalize_code(text: str) -> str | None:
    m = CODE_RE.match(text.strip().upper())
    return f"{m.group(1)}-{m.group(2)}" if m else None


def new_join_code(db: Session, team_name: str) -> str:
    words = re.findall(r"[A-Za-z]+", team_name)
    prefix = "".join(w[0] for w in words[:2]).upper() or "T"
    while True:
        code = f"{prefix}-{secrets.randbelow(9 * 10 ** (CODE_DIGITS - 1)) + 10 ** (CODE_DIGITS - 1)}"
        if not db.scalar(select(Team.id).where(Team.join_code == code)):
            return code


def users_of(db: Session, team: Team) -> list[User]:
    """Participants in the team who registered on WhatsApp, leader first, then by join time."""
    return list(
        db.scalars(
            select(User).where(User.team_id == team.id).order_by(User.is_leader.desc(), User.updated_at, User.id)
        )
    )


def member_count(db: Session, team: Team) -> int:
    users = db.scalar(select(func.count(User.id)).where(User.team_id == team.id)) or 0
    entered = db.scalar(select(func.count(TeamMember.id)).where(TeamMember.team_id == team.id)) or 0
    return users + entered


def lead_of(db: Session, team: Team) -> User | None:
    return db.scalar(select(User).where(User.team_id == team.id, User.is_leader.is_(True)).limit(1))


def size_text(db: Session, team: Team) -> str:
    cfg = get_team_settings(db)
    count = member_count(db, team)
    text = f"*{count}/{cfg['team_max_members']}*"
    if count < cfg["team_min_members"]:
        text += f" (at least {cfg['team_min_members']} needed)"
    return text


def summary(db: Session, team: Team) -> str:
    lines = [
        f"🏆 Team: *{team.name}*",
        f"🔑 Join code: *{team.join_code}*",
        f"👥 Members: {size_text(db, team)}",
        *([f"🎯 Problem statement: *{p.title}*"] if (p := problem_of(db, team)) else []),
        *(["🔒 Locked by the organisers: members can't join or leave."] if is_locked(db, team) else []),
        "",
    ]
    # Names only: emails and student IDs stay with the organisers (the dashboard), not on every teammate's phone.
    people = [(u.name, u.is_leader) for u in users_of(db, team)]
    people += [
        (m.name, False)
        for m in db.scalars(select(TeamMember).where(TeamMember.team_id == team.id).order_by(TeamMember.id))
    ]
    for i, (name, leader) in enumerate(people, 1):
        lines.append(f"{i}. *{name}*{'  👑 Leader' if leader else ''}")
    return "\n".join(lines)


# ---------- problem statements ----------

def problem_statements(db: Session, status: str = OPEN) -> list[ProblemStatement]:
    return list(db.scalars(select(ProblemStatement).where(ProblemStatement.status == status).order_by(ProblemStatement.id)))


def team_counts(db: Session) -> dict[int, int]:
    """Teams per problem statement id."""
    return dict(db.execute(
        select(Team.problem_statement_id, func.count(Team.id)).where(Team.problem_statement_id.is_not(None))
        .group_by(Team.problem_statement_id)
    ).all())


def available_problems(db: Session, team: Team) -> list[ProblemStatement]:
    """Open problem statements this team's leader may pick: not full (max_teams), or already the team's."""
    counts = team_counts(db)
    return [p for p in problem_statements(db)
            if p.max_teams is None or counts.get(p.id, 0) < p.max_teams or team.problem_statement_id == p.id]


def title_taken(db: Session, title: str, exclude_id: int | None = None) -> bool:
    clash = select(ProblemStatement.id).where(func.lower(ProblemStatement.title) == title.lower())
    if exclude_id is not None:
        clash = clash.where(ProblemStatement.id != exclude_id)
    return db.scalar(clash.limit(1)) is not None


def problem_of(db: Session, team: Team) -> ProblemStatement | None:
    return db.get(ProblemStatement, team.problem_statement_id) if team.problem_statement_id else None


def problem_text(problem: ProblemStatement) -> str:
    waiting = " _(waiting for the organisers' approval)_" if problem.status == PROPOSED else ""
    return f"🎯 Problem statement: *{problem.title}*{waiting}" + (f"\n\n{problem.description}" if problem.description else "")


def drop_proposal(db: Session, team: Team) -> None:
    """Remove the team's own proposal that is still waiting for approval (it chose or proposed something else)."""
    p = problem_of(db, team)
    if p is not None and p.status == PROPOSED and p.proposed_by_team_id == team.id:
        team.problem_statement_id = None
        db.delete(p)
        db.flush()


def can_choose_problem(db: Session, user: User, team: Team) -> bool:
    mode = problem_mode(db)
    if not user.is_leader or mode == ADMIN_ASSIGNS or is_locked(db, team):
        return False
    return can_propose(mode) or bool(available_problems(db, team))


def _choice_list(items: list[ProblemStatement], propose: bool) -> dict:
    """The problem statements to pick (plus "propose our own"): a list message, or numbered text when too long."""
    rows = [{"id": f"{PROBLEM_PREFIX}{p.id}", "title": p.title, "description": p.description.split("\n")[0]} for p in items]
    if propose:
        rows.append({"id": PROPOSE_ID, "title": "✍️ Propose our own", "description": "Your team's own idea, approved by the organisers"})
    if len(rows) <= whatsapp.MAX_ROWS:
        return {"type": "list", "text": f"🎯 Choose your team's *problem statement* 👇\n{LATER_TEXT}", "button": "Choose", "rows": rows}
    lines = "\n".join(f"{i}. *{p.title}*" for i, p in enumerate(items, 1))
    own = "\nOr send *propose* to suggest your own." if propose else ""
    return text_msg(f"🎯 Choose your team's *problem statement*: send its number.\n\n{lines}{own}\n\n{LATER_TEXT}")


def ask_problem(db: Session, user: User, team: Team) -> dict:
    """Start the leader's choice: the list to pick from, or straight to proposing when there is nothing to pick."""
    mode = problem_mode(db)
    items = available_problems(db, team) if can_pick(mode) else []
    if not items:
        user.awaiting = "problem_title"
        return text_msg(TITLE_PROMPT)
    user.awaiting = "problem"
    return _choice_list(items, can_propose(mode))


def _picked_problem(db: Session, team: Team, text: str, reply_id: str) -> ProblemStatement | None:
    """The available problem statement a list tap (reply id) or a typed number refers to."""
    items = available_problems(db, team)
    if reply_id.startswith(PROBLEM_PREFIX):
        pid = reply_id[len(PROBLEM_PREFIX):]
        return next((p for p in items if str(p.id) == pid), None)
    number = text.strip().rstrip(".")
    if not number.isdigit():
        return None
    return items[int(number) - 1] if 0 < int(number) <= len(items) else None


def _teammates(db: Session, user: User, team: Team, text: str) -> list[tuple[str, str]]:
    return [(u.phone, text) for u in users_of(db, team) if u.id != user.id]


def _propose_title(db: Session, user: User, team: Team, text: str) -> FlowResult:
    from .schemas import PROBLEM_TITLE_MAX

    title = " ".join(text.split())[:PROBLEM_TITLE_MAX]
    if len(title) < 3:
        return FlowResult([text_msg("Please send a title of at least 3 characters, or *cancel*.")])
    own = problem_of(db, team)
    own_id = own.id if own is not None and own.status == PROPOSED else None
    if title_taken(db, title, own_id):
        return FlowResult([text_msg("There's already a problem statement with that title. Please send a different one.")])
    drop_proposal(db, team)
    p = ProblemStatement(title=title, status=PROPOSED, proposed_by_team_id=team.id)
    db.add(p)
    db.flush()
    team.problem_statement_id, team.problem_source = p.id, SOURCE_LEADER
    user.awaiting = "problem_desc"
    return FlowResult([text_msg(DESC_PROMPT)])


def _propose_description(db: Session, user: User, team: Team, text: str) -> FlowResult | None:
    from .schemas import PROBLEM_DESCRIPTION_MAX

    user.awaiting = None
    p = problem_of(db, team)
    if p is None or p.status != PROPOSED:
        return None
    if _normalized(text) not in SKIP_WORDS:
        p.description = text.strip()[:PROBLEM_DESCRIPTION_MAX]
    db.flush()
    return FlowResult(
        [text_msg(f"📨 Sent to the organisers for approval.\n\n{problem_text(p)}\n\nWe'll message you when they decide.")],
        _teammates(db, user, team, f"📨 *{user.name}* proposed your team's problem statement: *{p.title}* (waiting for approval)"),
    )


def _problem_flow(db: Session, user: User, team: Team, text: str, reply_id: str, is_question: bool) -> FlowResult | None:
    """See the team's problem statement; the leader picks one ("problem", then a row or number) or proposes
    the team's own (a title, then a description), as problem_mode allows."""
    t = _normalized(text)
    step = user.awaiting if user.awaiting in PROBLEM_STEPS else None
    tapped = reply_id.startswith(PROBLEM_PREFIX)
    if not step and not tapped and t not in PROBLEM_WORDS:
        return None
    current = problem_of(db, team)
    if not can_choose_problem(db, user, team):
        user.awaiting = None
        if current:
            return FlowResult([text_msg(problem_text(current))])
        who = ("The organisers will share it." if problem_mode(db) == ADMIN_ASSIGNS
               else "Your team leader can choose it by sending *problem*.")
        return FlowResult([text_msg(f"*{team.name}* doesn't have a problem statement yet. {who}")])
    if step and t in CANCEL_WORDS:
        user.awaiting = None
        return FlowResult([text_msg("OK. Send *problem* when you're ready. 👍")])
    if reply_id == PROPOSE_ID or (step == "problem" and t in PROPOSE_WORDS and can_propose(problem_mode(db))):
        user.awaiting = "problem_title"
        return FlowResult([text_msg(TITLE_PROMPT)])
    if step == "problem_title":
        return None if is_question else _propose_title(db, user, team, text)
    if step == "problem_desc":
        return _propose_description(db, user, team, text)
    if step == "problem" or tapped:
        if problem := _picked_problem(db, team, text, reply_id):
            if problem.id != team.problem_statement_id:
                drop_proposal(db, team)
            team.problem_statement_id, team.problem_source = problem.id, SOURCE_LEADER
            user.awaiting = None
            db.flush()
            return FlowResult([text_msg(f"✅ {problem_text(problem)}\n\nSend *problem* any time to see or change it.")],
                              _teammates(db, user, team, f"🎯 *{user.name}* chose your team's problem statement: *{problem.title}*"))
        if is_question or len(t.split()) > 3:
            return None  # something else (a question, a quiz answer): the choice stays open
        return FlowResult([text_msg("Please tap *Choose* and pick one of the problem statements, or send *cancel*."),
                           ask_problem(db, user, team)])
    msgs = [text_msg(f"{problem_text(current)}\n\nYou can change it below.")] if current else []
    return FlowResult(msgs + [ask_problem(db, user, team)])


def _normalized(text: str) -> str:
    return " ".join((text or "").lower().replace("*", "").split()).strip(" .!")


def _choice(text: str, reply_id: str, loose: bool) -> str | None:
    if reply_id == CREATE_ID:
        return "create"
    if reply_id == JOIN_ID:
        return "join"
    t = _normalized(text)
    if t in CREATE_WORDS or (loose and t.startswith("create")):
        return "create"
    if t in JOIN_WORDS or (loose and t.startswith("join")):
        return "join"
    return None


# ---------- actions (caller commits) ----------

def create(db: Session, user: User, name: str) -> tuple[Team | None, str | None]:
    taken = (
        f"A team called *{name}* already exists. 🤔 If it's yours, ask your team leader for the join code "
        "and tap *Join a team*. Otherwise, send a different team name."
    )
    if find_by_name(db, name):
        return None, taken
    team = Team(name=name, join_code=new_join_code(db, name))
    try:
        with db.begin_nested():  # someone may create the same name / code at the same moment
            db.add(team)
            db.flush()
    except IntegrityError:
        return None, taken
    user.team_id = team.id
    user.is_leader = True
    user.awaiting = None
    db.flush()
    return team, None


def join(db: Session, user: User, code: str) -> tuple[Team | None, str | None]:
    # Lock the team row so two people joining at once can't both take the last place.
    # populate_existing: re-read even if this session cached the team, or a lock an admin just set is missed.
    team = db.scalar(
        select(Team).where(Team.join_code == code).with_for_update().execution_options(populate_existing=True)
    )
    if team is None:
        return None, f"I couldn't find a team with the code *{code}*. Please check it with your team leader and send it again."
    if is_locked(db, team):
        return None, f"Sorry, *{team.name}* has been locked by the organisers, so no one else can join. 🔒 You can join or create a different team."
    limit = get_team_settings(db)["team_max_members"]
    if member_count(db, team) >= limit:
        return None, f"Sorry, *{team.name}* is already full ({limit}/{limit} members). 😕 You can join or create a different team."
    user.team_id = team.id
    user.is_leader = False
    user.awaiting = None
    user.updated_at = utcnow()  # join order
    db.flush()
    return team, None


def leave(db: Session, user: User) -> list[tuple[str, str]]:
    """Remove the user from their team. Returns WhatsApp notifications (phone, text) for teammates."""
    team = db.get(Team, user.team_id) if user.team_id else None
    if team is None:
        return []
    was_leader = user.is_leader
    user.team_id = None
    user.is_leader = False
    user.awaiting = None
    db.flush()

    remaining = users_of(db, team)
    if not remaining:
        if not db.scalar(select(TeamMember.id).where(TeamMember.team_id == team.id).limit(1)):
            db.delete(team)  # nobody left
            db.flush()
        return []
    notes = []
    if was_leader:
        remaining[0].is_leader = True
        db.flush()
        notes.append((remaining[0].phone, f"👑 *{user.name}* left *{team.name}*, so you're now the *team leader*."))
    else:
        lead = lead_of(db, team)
        if lead:
            notes.append((lead.phone, f"ℹ️ *{user.name}* left *{team.name}*. Members: {size_text(db, team)}."))
    return notes


# ---------- conversation (registered participants) ----------

def pending_prompt(db: Session, user: User) -> dict | None:
    """What the team flow is waiting for from this user, if anything."""
    if user.team_id:
        team = db.get(Team, user.team_id)
        if user.awaiting not in PROBLEM_STEPS or not can_choose_problem(db, user, team):
            return None
        if user.awaiting == "problem_title":
            return text_msg(TITLE_PROMPT)
        if user.awaiting == "problem_desc":
            return text_msg(DESC_PROMPT)
        return ask_problem(db, user, team)
    if not user.is_registered or not get_live(db)["live"] or all_locked(db):
        return None
    if user.awaiting == "team_name":
        return text_msg("What's your *team name*? ✍️ (or tap *Join a team* if you have a join code)\n"
                        "Send *cancel* to go back.")
    if user.awaiting == "join_code":
        return text_msg(f"Please send your team's *join code* (your team leader has it, e.g. *{EXAMPLE_CODE}*). 🔑\n"
                        "Send *cancel* to go back.")
    return buttons_msg("Are you creating a new team or joining an existing team? 🏆 Tap a button below 👇")


def handle(db: Session, user: User, text: str, reply_id: str, is_question: bool) -> FlowResult | None:
    """Handle a team-flow message from a registered participant. None = not a team-flow message."""
    t = _normalized(text)

    if user.team_id:
        team = db.get(Team, user.team_id)
        if t in MY_TEAM_WORDS:
            return FlowResult([text_msg(summary(db, team) + "\n\nShare the join code with teammates so they can join.")])
        if t in LEAVE_WORDS:
            if is_locked(db, team):
                return FlowResult([text_msg(f"*{team.name}* is locked by the organisers, so you can't leave it. 🔒 Please contact them if you need a change.")])
            notes = leave(db, user)
            msgs = [text_msg(f"You've left *{team.name}*. 👋")]
            if prompt := pending_prompt(db, user):
                msgs.append(prompt)
            return FlowResult(msgs, notes)
        if reply_id in (CREATE_ID, JOIN_ID):
            if is_locked(db, team):
                return FlowResult([text_msg(f"You're already in *{team.name}*, and teams are locked by the organisers. 🔒")])
            return FlowResult([text_msg(f"You're already in *{team.name}*. Send *leave team* first if you want to switch.")])
        return _problem_flow(db, user, team, text, reply_id, is_question)

    if all_locked(db):
        if reply_id in (CREATE_ID, JOIN_ID) or t in MY_TEAM_WORDS or user.awaiting in ("team_name", "join_code"):
            user.awaiting = None
            return FlowResult([text_msg(LOCKED_ALL_TEXT)])
        return None

    if not get_live(db)["live"]:
        if reply_id in (CREATE_ID, JOIN_ID) or t in MY_TEAM_WORDS:
            return FlowResult([text_msg("Team formation opens when the hackathon goes live. We'll message you here then! 🙌")])
        return None

    step = user.awaiting if user.awaiting in ("team_name", "join_code") else "team_choice"
    if step != "team_choice" and t in CANCEL_WORDS:  # a way out of a half-finished team step
        user.awaiting = None
        return FlowResult([pending_prompt(db, user)])
    choice = _choice(text, reply_id, loose=step == "team_choice")
    if choice:
        user.awaiting = "team_name" if choice == "create" else "join_code"
        return FlowResult([pending_prompt(db, user)])
    if is_question:
        return None

    if step == "team_name":
        name = clean_team_name(text)
        if not name:
            return None
        team, error = create(db, user, name)
        if error:
            return FlowResult([text_msg(error)])
        cfg = get_team_settings(db)
        need = f" (at least {cfg['team_min_members']} needed)" if cfg["team_min_members"] > 1 else ""
        msgs = [text_msg(
            f"✅ Team *{team.name}* created!\n"
            f"Share this join code with your teammates: *{team.join_code}*\n"
            f"Members so far: *1/{cfg['team_max_members']}*{need}\n\n"
            "Send *my team* any time to see who has joined."
        )]
        if can_choose_problem(db, user, team):
            msgs.append(ask_problem(db, user, team))
        return FlowResult(msgs)

    if step == "join_code":
        code = normalize_code(text)
        if not code:
            if len(t.split()) > 3:
                return None
            return FlowResult([text_msg(f"That doesn't look like a join code. It looks like *{EXAMPLE_CODE}*. Please check with your team leader. 🔑")])
        s = get_settings()
        key, window = f"join_fail:{user.id}", timedelta(minutes=s.join_failure_window_minutes)
        if s.join_failures_per_window > 0 and ratelimit.count(db, key, window) >= s.join_failures_per_window:
            return FlowResult([text_msg(JOIN_FAILURE_TEXT)])
        team, error = join(db, user, code)
        if error:
            if not db.scalar(select(Team.id).where(Team.join_code == code)):
                ratelimit.record(db, key, window)  # only codes that match no team count as guesses
            return FlowResult([text_msg(error)])
        size = size_text(db, team)
        lead = lead_of(db, team)
        notes = [(lead.phone, f"🎉 *{user.name}* (ID: {user.student_id}) joined *{team.name}*. Members: {size}.")] if lead else []
        names = ", ".join(f"*{u.name}*{' 👑' if u.is_leader else ''}" for u in users_of(db, team))
        return FlowResult([text_msg(
            f"✅ You've joined *{team.name}* ({size}).\nMembers: {names}\n\nSend *my team* any time to see your team."
        )], notes)
    return None
