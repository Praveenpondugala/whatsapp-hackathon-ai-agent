"""Request / response models for the HTTP API."""

import json
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from .agent import MAX_STUDENT_ID, MAX_TEAM_NAME
from .answers import QUESTION_MAX
from .whatsapp import TEXT_MAX

ID_PATTERN = r"^[^|]+$"  # ids end up inside WhatsApp button ids separated by "|"


def _json_list(v):
    return json.loads(v) if isinstance(v, str) else (v or [])


# ---------- auth / app ----------

class LoginIn(BaseModel):
    username: str = Field(max_length=200)
    password: str = Field(max_length=500)


ACCOUNT_PASSWORD_MIN = 12


class AccountIn(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9._@-]+$")
    password: str = Field(min_length=ACCOUNT_PASSWORD_MIN, max_length=500)
    role: str = Field(pattern="^(admin|judge)$")


class AccountOut(BaseModel):
    id: int
    username: str
    role: str
    created_at: datetime

    model_config = {"from_attributes": True}


class AuditEventOut(BaseModel):
    id: int
    actor: str
    action: str
    status: int | None
    ip: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


AUDIT_PAGE_DEFAULT = 50
AUDIT_PAGE_MAX = 200


class AuditPage(BaseModel):
    items: list[AuditEventOut]
    total: int  # matching events across all pages
    actors: list[str]  # everyone in the log, for the "who" filter


class AppSettings(BaseModel):
    """Shared by every admin: shown in the sidebar / login and used for the registration QR code."""

    app_name: str = Field(min_length=1, max_length=60)
    event_name: str = Field(max_length=80)  # {event} in WhatsApp messages
    whatsapp_number: str = Field("", max_length=20, pattern=r"^(\+?\d{8,15})?$")
    qr_message: str = Field(min_length=1, max_length=200)


class AppSettingsPatch(BaseModel):
    app_name: str | None = Field(None, min_length=1, max_length=60)
    event_name: str | None = Field(None, min_length=1, max_length=80)
    whatsapp_number: str | None = Field(None, max_length=20, pattern=r"^(\+?\d{8,15})?$")
    qr_message: str | None = Field(None, min_length=1, max_length=200)

    @field_validator("whatsapp_number", mode="before")
    @classmethod
    def _digits(cls, v):
        return None if v is None else "".join(ch for ch in str(v) if ch.isdigit() or ch == "+")


class AppSettingsOut(AppSettings):
    whatsapp_configured: bool
    webhook_signature_check: bool
    llm_providers: list[str]


# ---------- users ----------

class UserOut(BaseModel):
    id: int
    phone: str
    name: str | None
    email: str | None
    is_registered: bool
    registered_at: datetime | None
    created_at: datetime
    student_id: str | None = None
    team_id: int | None = None
    team_name: str | None = None
    is_leader: bool = False
    extra: dict = {}

    model_config = {"from_attributes": True}


USERS_PAGE_DEFAULT = 50
USERS_PAGE_MAX = 200  # largest page of participants one request returns


class UserPage(BaseModel):
    items: list[UserOut]
    total: int  # matching participants across all pages


class UserEditIn(BaseModel):
    name: str | None = Field(None, max_length=120)
    email: str | None = Field(None, max_length=254)
    student_id: str | None = Field(None, max_length=MAX_STUDENT_ID)


class MessageOut(BaseModel):
    id: int
    role: str
    text: str
    provider: str | None
    sources: list[str] = []
    created_at: datetime

    model_config = {"from_attributes": True}

    _parse_sources = field_validator("sources", mode="before")(_json_list)


# ---------- registration templates ----------

class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    config: dict


class TemplateOut(BaseModel):
    id: int
    name: str
    is_active: bool
    config: dict
    updated_at: datetime


class PreviewIn(BaseModel):
    config: dict
    state: dict | None = None
    text: str = Field("", max_length=2000)
    reply_id: str = Field("", max_length=200)


# ---------- teams ----------

class TeamIn(BaseModel):
    name: str = Field(min_length=2, max_length=MAX_TEAM_NAME)


class LockIn(BaseModel):
    locked: bool


class MemberIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str | None = Field(None, max_length=254)
    student_id: str | None = Field(None, max_length=MAX_STUDENT_ID)
    phone: str | None = Field(None, max_length=32)


class TeamSettings(BaseModel):
    team_min_members: int = Field(ge=1, le=50)
    team_max_members: int = Field(ge=1, le=50)

    @model_validator(mode="after")
    def _min_not_above_max(self):
        if self.team_min_members > self.team_max_members:
            raise ValueError("Minimum team size can't be larger than the maximum")
        return self


class TeamSettingsOut(BaseModel):
    values: TeamSettings
    defaults: TeamSettings


# ---------- problem statements and feedback ----------

PROBLEM_TITLE_MAX = 120
PROBLEM_DESCRIPTION_MAX = 2000
MAX_TEAMS_PER_PROBLEM = 1000
FEEDBACK_MAX = 3000  # leaves room for the heading and score in one WhatsApp message (TEXT_MAX)
SCORE_MAX = 100


class ProblemStatementIn(BaseModel):
    title: str = Field(min_length=2, max_length=PROBLEM_TITLE_MAX)
    description: str = Field("", max_length=PROBLEM_DESCRIPTION_MAX)
    max_teams: int | None = Field(None, ge=1, le=MAX_TEAMS_PER_PROBLEM)  # None = no limit


class ProblemModeIn(BaseModel):
    mode: str = Field(pattern="^(admin|pick|propose|pick_or_propose)$")  # teams.PROBLEM_MODES


REJECT_REASON_MAX = 500


class ProblemRejectIn(BaseModel):
    reason: str = Field("", max_length=REJECT_REASON_MAX)  # sent to the team


class TeamProblemIn(BaseModel):
    problem_statement_id: int | None = None
    notify: bool = True  # tell the team on WhatsApp


class FeedbackIn(BaseModel):
    feedback: str | None = Field(None, max_length=FEEDBACK_MAX)
    score: int | None = Field(None, ge=0, le=SCORE_MAX)


class LiveIn(BaseModel):
    message: str | None = Field(None, max_length=1000)


# ---------- question sets (polls) ----------

QUESTION_TYPES = ("poll", "multi", "text")  # single choice | multiple answers | typed answer


class BroadcastQuestion(BaseModel):
    id: str = Field(min_length=1, max_length=64, pattern=ID_PATTERN)
    type: str = "poll"
    text: str = Field(max_length=QUESTION_MAX)
    options: list[str] = Field([], max_length=10)
    # Correct answer(s) for the leaderboard. poll: the right option. multi: every right option (all of them,
    # and only them, must be picked). text: accepted typed answers (ignoring case and extra spaces).
    # Empty = not scored.
    correct: list[str] = Field([], max_length=10)


class BroadcastIn(BaseModel):
    set_id: str = Field(min_length=1, max_length=64, pattern=ID_PATTERN)
    title: str = Field("", max_length=200)
    questions: list[BroadcastQuestion] = Field(min_length=1, max_length=50)


class QuestionSetIn(BaseModel):
    """Create or update a draft. `id` is optional on create (the server generates one)."""

    id: str | None = Field(None, min_length=1, max_length=64, pattern=ID_PATTERN)
    title: str = Field("", max_length=200)
    questions: list[BroadcastQuestion] = Field(min_length=1, max_length=50)
    # auto: each participant gets the next question as soon as they answer one.
    # manual: the admin releases each question when they choose (a live, host-paced quiz).
    pacing: Literal["auto", "manual"] = "auto"


class QuestionSetOut(BaseModel):
    id: str
    title: str
    status: str
    questions: list[dict]
    created_at: datetime
    updated_at: datetime
    sent_at: datetime | None
    copied_from: str | None
    pacing: str = "auto"
    released: int = 0  # questions sent to participants so far (all of them once an auto set is sent)
    released_at: list[datetime] = []  # when each released question went out
    respondents: int = 0  # participants with at least one answer
    answers: int = 0


AUDIENCE_KINDS = ("all", "users", "teams", "no_team", "not_answered")


class AudienceIn(BaseModel):
    """Who a send goes to; always registered participants only (audience.py).
    all | users (user_ids) | teams (team_ids) | no_team | not_answered (set_id: hasn't answered every released question)."""

    kind: Literal[AUDIENCE_KINDS] = "all"  # type: ignore[valid-type]
    user_ids: list[int] = Field([], max_length=10000)
    team_ids: list[int] = Field([], max_length=2000)
    set_id: str | None = Field(None, max_length=64)

    @model_validator(mode="after")
    def _needs_its_list(self):
        if self.kind == "users" and not self.user_ids:
            raise ValueError("Pick at least one participant")
        if self.kind == "teams" and not self.team_ids:
            raise ValueError("Pick at least one team")
        if self.kind == "not_answered" and not self.set_id:
            raise ValueError("Pick the question set")
        return self


class SendIn(BaseModel):
    """Sending or releasing questions. expected_index (release): the question number the admin confirmed,
    so a stale screen can't release a different one."""

    audience: AudienceIn = AudienceIn()
    expected_index: int | None = Field(None, ge=0)


class AnnouncementIn(BaseModel):
    text: str = Field(min_length=1, max_length=TEXT_MAX)
    audience: AudienceIn = AudienceIn()


class AdminAnswersIn(BaseModel):
    """Answers an admin enters on a participant's behalf (e.g. collected on paper)."""

    user_id: int
    # question id -> answer; a list for multiple-answer questions
    answers: dict[str, str | list[str]] = Field(min_length=1)


class PollAnswerOut(BaseModel):
    id: int
    set_id: str
    set_title: str
    question_id: str
    question_text: str
    answer: str
    answered_at: datetime
    user_id: int
    name: str | None
    email: str | None
    phone: str
    question_type: str = "poll"
    source: str = "whatsapp"


# ---------- knowledge base ----------

class DocumentOut(BaseModel):
    id: int
    filename: str
    size_bytes: int
    status: str
    error: str | None
    chunk_count: int
    chunk_size: int | None
    chunk_overlap: int | None
    outdated: bool = False  # indexed with chunk settings that differ from the current ones
    can_reindex: bool = False  # extracted text is stored (older uploads can't be re-indexed)
    created_at: datetime

    model_config = {"from_attributes": True}


class ChunkOut(BaseModel):
    document: str
    document_id: int
    chunk_index: int
    text: str
    score: float
    used: bool = True  # passed the score cutoff, i.e. would be given to the LLM


class RagSettings(BaseModel):
    chunk_size: int = Field(ge=100, le=2000)
    chunk_overlap: int = Field(ge=0, le=500)
    rag_top_k: int = Field(ge=1, le=20)
    rag_min_score: float = Field(ge=0, le=1)
    rag_rules_min_score: float = Field(ge=0, le=1)
    answer_max_chars: int = Field(ge=80, le=1500)

    @model_validator(mode="after")
    def _overlap_smaller_than_chunk(self):
        if self.chunk_overlap * 2 > self.chunk_size:
            raise ValueError("chunk_overlap must be at most half of chunk_size")
        return self


class RagSettingsOut(BaseModel):
    values: RagSettings
    defaults: RagSettings
    embedding_model: str
    embedding_dim: int
    outdated_documents: int


class RagQueryIn(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    top_k: int | None = Field(None, ge=1, le=20)
    min_score: float | None = Field(None, ge=0, le=1)
    generate: bool = True


class RagQueryOut(BaseModel):
    query: str
    params: dict
    chunks: list[ChunkOut]
    answer: str | None
    provider: str | None
    sources: list[str]
    prompt: str | None
    note: str | None
    timings: dict


# ---------- test bot ----------

class SimulateIn(BaseModel):
    phone: str = Field(min_length=3, max_length=32, pattern=r"^\+?\d+$")
    text: str = Field("", max_length=2000)
    reply_id: str = Field("", max_length=200)  # id of a tapped button / list row


class SimulatedMessage(BaseModel):
    to: str
    type: str  # text | buttons | list
    text: str
    buttons: list[dict] = []  # [{"id", "title"}] (list rows too)
    provider: str | None = None
    sources: list[str] = []


class SimulateOut(BaseModel):
    messages: list[SimulatedMessage]
    user: UserOut | None
