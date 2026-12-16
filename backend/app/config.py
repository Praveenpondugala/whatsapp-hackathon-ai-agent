import logging
import secrets
from functools import lru_cache

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

log = logging.getLogger(__name__)

# Values that ship in the repo (.env.example, old defaults). Never accepted as real secrets.
DEFAULT_JWT_SECRETS = ("", "change-me", "replace-with-a-long-random-string")
DEFAULT_ADMIN_PASSWORDS = ("", "admin123", "change-this-password")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # App
    app_env: str = "development"  # development | production | test
    app_name: str = "Registration Bot"
    event_name: str = "our event"
    # Team size defaults; admins can change them in the dashboard (stored in app_settings)
    team_min_members: int = 1
    team_max_members: int = 4
    database_url: str = "postgresql+psycopg://app:app@localhost:5433/registrations"  # needs pgvector
    cors_origins: str = "http://localhost:5173,http://localhost:3000"

    # Capacity. Sized so ~250 participants messaging at the same moment are answered within seconds.
    # Every inbound worker can hold one session connection plus one advisory-lock connection, so keep
    # db_pool_size + db_max_overflow + lock pool below Postgres max_connections (docker-compose sets 200).
    # Threads processing WhatsApp messages; 0 = inline (tests). Mostly waiting on WhatsApp / the LLM, so
    # many threads are cheap: 64 lets ~250 simultaneous questions be answered without a long backlog.
    inbound_workers: int = 64
    broadcast_concurrency: int = 32  # parallel sends for go-live / question-set / announcement broadcasts
    background_jobs: bool = True  # run broadcasts in the background with progress (off in tests: run inline)
    db_pool_size: int = 30
    db_max_overflow: int = 40
    db_pool_timeout: int = 20  # seconds to wait for a free connection before failing

    # Admin auth
    admin_username: str = "admin"
    admin_password: str = "admin123"
    jwt_secret: str = "change-me"
    jwt_expire_minutes: int = 60 * 12

    # Public demo: adds a read-only "demo" sign-in that the login screen offers to anyone. It can open every
    # page and use the Test Bot and RAG playground (rate-limited per IP), but cannot change anything else.
    # The demo password is public by design: never run a demo deployment with real participant data.
    demo_mode: bool = False
    demo_username: str = "demo"
    demo_password: str = "try-the-demo"
    demo_actions_per_window: int = 30  # Test Bot messages + playground queries per client IP
    demo_window_minutes: int = 10
    demo_max_participants: int = 300  # the demo refuses new Test Bot numbers beyond this many saved participants

    # Where the built dashboard is served from by the backend itself (single-container deployments).
    # Empty = the backend serves only the API (docker-compose serves the dashboard with nginx).
    static_dir: str = ""

    # WhatsApp Cloud API (Meta)
    # (the second env name of each pair is also accepted)
    whatsapp_token: str = Field("", validation_alias=AliasChoices("WHATSAPP_TOKEN", "WHATSAPP_ACCESS_TOKEN"))
    whatsapp_phone_number_id: str = ""
    whatsapp_verify_token: str = Field(
        "verify-me", validation_alias=AliasChoices("WHATSAPP_VERIFY_TOKEN", "WHATSAPP_WEBHOOK_VERIFY_TOKEN")
    )
    # optional: enables X-Hub-Signature-256 check
    whatsapp_app_secret: str = Field("", validation_alias=AliasChoices("WHATSAPP_APP_SECRET", "WHATSAPP_SECRET"))
    whatsapp_api_version: str = "v21.0"
    # Approved message template used for the "hackathon is live" push when a participant hasn't messaged in
    # the last 24 hours (WhatsApp only allows free-form / button messages inside that window).
    whatsapp_reengagement_template_name: str = ""
    whatsapp_reengagement_template_lang: str = "en_US"
    # Outbound rate limit. Cloud API default throughput is 80 messages/second per phone number.
    whatsapp_max_per_second: float = 80.0  # retries absorb an occasional 130429
    # Share of that rate broadcasts may use; the rest stays free for replies to people chatting.
    whatsapp_broadcast_share: float = 0.85
    whatsapp_send_retries: int = 3  # retries on rate limits / temporary Meta errors (with backoff)

    # LLM providers (tried in this order; rule-based flow if all fail)
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-haiku-5-5"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    llm_timeout_seconds: float = 20.0  # one provider call
    llm_deadline_seconds: float = 30.0  # the whole provider chain; then the best document excerpt is sent
    llm_breaker_failures: int = 3  # failures in a row before a provider is skipped (0 = never skip)
    llm_breaker_cooldown_seconds: int = 60  # how long it is skipped before one call tries it again
    llm_max_output_tokens: int = 1024  # cap on every provider's reply (cost / latency)
    history_messages: int = 10
    history_message_chars: int = 500  # each earlier message is cut to this length before it goes to the LLM
    # Knowledge-base questions one participant may ask per window (each is an LLM call). 0 = unlimited.
    llm_questions_per_window: int = 15
    llm_window_minutes: int = 10
    # Wrong join codes one participant may send per window before join attempts are paused (stops guessing).
    join_failures_per_window: int = 5
    join_failure_window_minutes: int = 60

    # RAG (knowledge base). Embeddings run locally with fastembed, so no API key is needed.
    # Changing the model to one with a different dimension requires a migration of document_chunks.
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    embedding_cache_dir: str | None = None  # set to /models in the Docker image
    chunk_size: int = 500  # characters; ~500 gave the best retrieval for bge-small in testing
    chunk_overlap: int = 100
    rag_top_k: int = 4
    # Cosine similarity; excerpts below this are not given to the LLM. With bge-small, chunks containing the
    # answer scored as low as ~0.40 while unrelated questions reached ~0.49, so keep this permissive and let
    # the LLM (told to answer only from relevant excerpts) do the filtering.
    rag_min_score: float = 0.4
    rag_rules_min_score: float = 0.6  # stricter: used when replying with a raw excerpt (no LLM)
    answer_max_chars: int = 300  # max length of a knowledge-base answer sent on WhatsApp
    max_upload_mb: int = 20
    max_upload_files: int = 10
    login_max_attempts: int = 10  # per client IP within login_window_minutes
    login_window_minutes: int = 10

    @model_validator(mode="after")
    def _replace_default_secrets(self):
        """Outside production and tests, a default JWT secret or admin password is replaced by a random one.

        Otherwise `cp .env.example .env` would start a server whose admin tokens anyone can forge with the
        published secret. Production refuses to start instead (see security_problems). The generated values
        last for this process only: sessions end when it restarts. Set real values in .env to keep them.
        """
        if self.app_env.lower() in ("prod", "production", "test"):
            return self
        if self.jwt_secret in DEFAULT_JWT_SECRETS or len(self.jwt_secret) < 32:
            self.jwt_secret = secrets.token_hex(32)
            log.warning("JWT_SECRET is not set to a strong value: using a random one for this run (sign-ins end on restart).")
        if self.admin_password in DEFAULT_ADMIN_PASSWORDS or len(self.admin_password) < 12:
            self.admin_password = secrets.token_urlsafe(12)
            log.warning("ADMIN_PASSWORD is not set to a strong value. Sign in as '%s' with the temporary password: %s",
                        self.admin_username, self.admin_password)
        return self

    @property
    def whatsapp_enabled(self) -> bool:
        return bool(self.whatsapp_token and self.whatsapp_phone_number_id)

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in ("prod", "production")

    def security_problems(self) -> list[str]:
        """Settings that are unsafe for a public deployment."""
        problems = []
        if self.admin_password in DEFAULT_ADMIN_PASSWORDS or len(self.admin_password) < 12:
            problems.append("ADMIN_PASSWORD is a default or shorter than 12 characters")
        if self.jwt_secret in DEFAULT_JWT_SECRETS or len(self.jwt_secret) < 32:
            problems.append("JWT_SECRET is a default or shorter than 32 characters")
        # A demo with no WhatsApp credentials refuses webhook calls outright, so it needs no app secret.
        if not self.whatsapp_app_secret and not (self.demo_mode and not self.whatsapp_enabled):
            problems.append("WHATSAPP_APP_SECRET is not set, so webhook signatures can't be verified")
        return problems

    def security_warnings(self) -> list[str]:
        """Worth fixing, but not a reason to refuse to start (logged at startup in every environment)."""
        warnings = []
        if self.whatsapp_verify_token in ("", "verify-me", "my-verify-token"):
            warnings.append("WHATSAPP_VERIFY_TOKEN is a default value; set a random one (and the same in Meta's webhook settings)")
        return warnings


@lru_cache
def get_settings() -> Settings:
    return Settings()
