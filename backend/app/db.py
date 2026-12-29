import json
from datetime import UTC, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    false,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from .config import get_settings

settings = get_settings()

_sqlite = settings.database_url.startswith("sqlite")
_connect_args = {"check_same_thread": False} if _sqlite else {}


def _pool_args(size: int, overflow: int) -> dict:
    if _sqlite:
        return {}
    return {"pool_size": size, "max_overflow": overflow, "pool_timeout": settings.db_pool_timeout, "pool_recycle": 1800}


engine = create_engine(
    settings.database_url, connect_args=_connect_args, pool_pre_ping=True,
    **_pool_args(settings.db_pool_size, settings.db_max_overflow),
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

# Per-participant advisory locks (inbound.user_lock) hold a connection of their own while the session
# works. They get a separate pool: sharing one let every connection be taken by sessions waiting for a
# lock connection, which stalled all message processing under load.
lock_engine = engine if _sqlite else create_engine(
    settings.database_url, pool_pre_ping=True,
    **_pool_args(settings.inbound_workers + settings.broadcast_concurrency, 10),
)


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    # Deterministic constraint names so Alembic migrations can alter/drop them later.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class User(Base):
    """One row per WhatsApp number. Registered once both name and email are set."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    phone: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    email: Mapped[str | None] = mapped_column(String(254), unique=True, nullable=True)
    # team-formation step after the hackathon goes live: team_choice | team_name | join_code
    awaiting: Mapped[str | None] = mapped_column(String(16), nullable=True)
    registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    opted_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # announcements off
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    student_id: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True)
    is_leader: Mapped[bool] = mapped_column(Boolean, default=False)
    extra_json: Mapped[str | None] = mapped_column(Text, nullable=True)  # answers to custom template questions
    reg_state_json: Mapped[str | None] = mapped_column(Text, nullable=True)  # in-progress template registration

    @property
    def is_registered(self) -> bool:
        return self.registered_at is not None

    team: Mapped["Team | None"] = relationship(lazy="joined")

    @property
    def extra(self) -> dict:
        return json.loads(self.extra_json) if self.extra_json else {}

    @property
    def team_name(self) -> str | None:
        return self.team.name if self.team else None


class Team(Base):
    """A hackathon team. Created by its leader on WhatsApp (or by an admin); others join with join_code."""

    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    join_code: Mapped[str | None] = mapped_column(String(16), unique=True, nullable=True)
    locked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # admin froze the roster
    problem_statement_id: Mapped[int | None] = mapped_column(
        ForeignKey("problem_statements.id", ondelete="SET NULL", use_alter=True), nullable=True, index=True
    )
    problem_source: Mapped[str | None] = mapped_column(String(16), nullable=True)  # admin | leader: who set it
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)  # from the organisers / judges
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    feedback_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProblemStatement(Base):
    """A challenge teams work on: assigned by an admin or chosen by the team leader on WhatsApp."""

    __tablename__ = "problem_statements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(120), unique=True)
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    # open: teams can be given it / pick it. proposed: a team's own idea, waiting for an admin to approve it.
    status: Mapped[str] = mapped_column(String(16), default="open", server_default="open", index=True)
    proposed_by_team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), nullable=True)
    max_teams: Mapped[int | None] = mapped_column(Integer, nullable=True)  # leaders can't pick it once this many have it
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TeamMember(Base):
    """A teammate entered by the team leader. The leader themself is a User with is_leader=True."""

    __tablename__ = "team_members"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(254), unique=True, nullable=True)
    student_id: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    extra_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RegistrationTemplate(Base):
    """Admin-editable registration flow. Exactly one may be active; config is JSON (see registration.py)."""

    __tablename__ = "registration_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    config_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_user_id_role_created_at", "user_id", "role", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16))  # "user" | "assistant"
    text: Mapped[str] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(String(16), nullable=True)  # which LLM answered
    wa_message_id: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    sources: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON list of document names used
    # Outbound only: delivery status reported by WhatsApp (accepted | sent | delivered | read | failed)
    wa_status: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    wa_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Outbound only: what the message was, so a swipe-reply or a delivery report can be traced back to it.
    # q|<set_id>|<question_id> for a question (survey.py), a|<announcement_id> for an announcement.
    ref: Mapped[str | None] = mapped_column(String(160), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class QuestionSet(Base):
    """A reusable set of questions (stored as JSON), shared by every admin.

    Lifecycle: draft (editable) -> sent (locked, so answers always match the questions people saw).
    To reuse a set, duplicate it into a new draft; each send is its own round with its own answers.
    """

    __tablename__ = "question_sets"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # id generated by the admin UI
    title: Mapped[str] = mapped_column(String(200), default="")
    # [{"id", "type": "poll" | "multi" | "text", "text", "options": [...], "correct": [...]}]
    questions_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)  # draft | sent
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    copied_from: Mapped[str | None] = mapped_column(String(64), nullable=True)  # set this was duplicated from
    # auto: everyone gets the next question as soon as they answer one.
    # manual: the admin releases each question when they choose (a live, host-paced quiz).
    pacing: Mapped[str] = mapped_column(String(16), default="auto")
    # manual sets only: when each released question went out, in question order (ISO times); its length
    # is how many are released. An auto set releases every question when it is sent.
    releases_json: Mapped[str] = mapped_column(Text, default="[]")


class PollAnswer(Base):
    """One candidate's answer to one question. Tapping again replaces the earlier answer."""

    __tablename__ = "poll_answers"
    __table_args__ = (UniqueConstraint("set_id", "question_id", "user_id", name="uq_poll_answers_one_per_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    set_id: Mapped[str] = mapped_column(ForeignKey("question_sets.id", ondelete="CASCADE"), index=True)
    question_id: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    answer: Mapped[str] = mapped_column(Text)
    answered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    source: Mapped[str] = mapped_column(String(16), default="whatsapp")  # whatsapp | admin (entered by an admin)
    # When the question was sent to this participant: leaderboard speed counts from here, so whoever is
    # last in a broadcast isn't slower on paper. None (older answers, admin-entered): the release time is used.
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Document(Base):
    """An uploaded knowledge-base file. Text is split into DocumentChunk rows for retrieval."""

    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="processing")  # processing | ready | failed
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)  # extracted text, kept for re-indexing
    chunk_size: Mapped[int | None] = mapped_column(Integer, nullable=True)  # chunk settings used for the
    chunk_overlap: Mapped[int | None] = mapped_column(Integer, nullable=True)  # current index
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    embedding = mapped_column(Vector(settings.embedding_dim), nullable=False)

    __table_args__ = (
        Index(
            "ix_document_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )


class InboundEvent(Base):
    """An acknowledged WhatsApp message not handled yet (inbox.py)."""

    __tablename__ = "inbound_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    payload: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BroadcastJob(Base):
    """One admin send to many participants (question set, release, go-live, remind, announcement), run in the
    background (jobs.py) so the dashboard can show progress instead of waiting on one long request."""

    __tablename__ = "broadcast_jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))  # questions | release | go_live | remind | announcement
    label: Mapped[str] = mapped_column(String(200), default="")  # what was sent, for the dashboard
    status: Mapped[str] = mapped_column(String(16), default="running", index=True)  # running | done | failed | interrupted
    total: Mapped[int] = mapped_column(Integer, default=0)
    done: Mapped[int] = mapped_column(Integer, default=0)
    result_json: Mapped[str] = mapped_column(Text, default="{}")  # outbound.summarize counts (+ names)
    spec_json: Mapped[str | None] = mapped_column(Text, nullable=True)  # what to send, to resume after a restart
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BroadcastRecipient(Base):
    """One participant of a running job (jobs.py). Removed when the job ends."""

    __tablename__ = "broadcast_recipients"
    __table_args__ = (UniqueConstraint("job_id", "user_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("broadcast_jobs.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)  # None: not reached yet


class Announcement(Base):
    """A message an admin sent to chosen participants (announcements.py)."""

    __tablename__ = "announcements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    audience_json: Mapped[str] = mapped_column(Text)  # the AudienceIn it was sent to
    job_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RateEvent(Base):
    """One counted action (an LLM question, a wrong join code) for per-participant rate limits (ratelimit.py).
    Kept in the database so limits hold across restarts and backend processes."""

    __tablename__ = "rate_events"
    __table_args__ = (Index("ix_rate_events_key_created_at", "key", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(80))  # e.g. "llm:42", "join_fail:42"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AdminAccount(Base):
    """A dashboard account added by an admin (auth.py). The ADMIN_USERNAME account from the environment is
    not stored here: it always exists, with the admin role, so the owner can't be locked out."""

    __tablename__ = "admin_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16))  # admin | judge
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditEvent(Base):
    """One change made from the dashboard (any successful admin POST / PUT / PATCH / DELETE) or a sign-in."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor: Mapped[str] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(255))  # e.g. "PUT /api/admin/teams/3/feedback", "sign in failed"
    status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class AppSetting(Base):
    """Runtime-editable settings (RAG parameters, team size, go-live state) that override config.py."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)  # JSON-encoded
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
