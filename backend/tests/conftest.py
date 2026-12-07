"""Test setup: a throwaway SQLite database, fake WhatsApp delivery, and no LLM / embedding calls.

Environment variables must be set before the app is imported, because settings and the DB engine are
created at import time.
"""

import json
import os
import tempfile

_DB_FILE = os.path.join(tempfile.mkdtemp(prefix="regbot-tests-"), "test.db")
os.environ.update(
    DATABASE_URL=f"sqlite:///{_DB_FILE}",
    ADMIN_USERNAME="admin",
    ADMIN_PASSWORD="test-password-123",
    JWT_SECRET="test-jwt-secret-with-enough-length",
    WHATSAPP_TOKEN="test-token",
    WHATSAPP_PHONE_NUMBER_ID="123456",
    WHATSAPP_APP_SECRET="",
    WHATSAPP_VERIFY_TOKEN="verify-me",
    EVENT_NAME="Test Hackathon",
    ANTHROPIC_API_KEY="",
    OPENAI_API_KEY="",
    GROQ_API_KEY="",
    APP_ENV="test",
    INBOUND_WORKERS="0",  # process webhooks inline so tests see the result immediately
    BROADCAST_CONCURRENCY="1",  # SQLite: one writer at a time
    BACKGROUND_JOBS="false",  # broadcasts finish before the request returns, so tests see the result
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db as dbm  # noqa: E402
from app import llm, rag, registration, whatsapp  # noqa: E402
from app.main import app  # noqa: E402


class FakeWhatsApp:
    """Records every Cloud API call. Phones in `unreachable` fail like messages outside the 24h window."""

    def __init__(self):
        self.sent: list[tuple[str, dict]] = []
        self.unreachable: set[str] = set()
        self.bulk: list[bool] = []  # per sent message: was it a (lower priority) broadcast send

    def post(self, to: str, message: dict, bulk: bool = False) -> str | None:
        if to in self.unreachable and message.get("type") != "template":
            return None
        self.sent.append((to, message))
        self.bulk.append(bulk)
        return f"wamid.test{len(self.sent)}"

    def texts_to(self, phone: str) -> list[str]:
        out = []
        for to, m in self.sent:
            if to != phone:
                continue
            if m["type"] == "text":
                out.append(m["text"]["body"])
            elif m["type"] == "interactive":
                out.append(m["interactive"]["body"]["text"])
            else:
                out.append(f"[{m['type']}]")
        return out


@pytest.fixture(autouse=True)
def database():
    dbm.Base.metadata.drop_all(dbm.engine)
    dbm.Base.metadata.create_all(dbm.engine)
    with dbm.SessionLocal() as s:
        s.add(dbm.RegistrationTemplate(
            name="Default", is_active=True, config_json=json.dumps(registration.DEFAULT_CONFIG)
        ))
        s.commit()
    yield


@pytest.fixture(autouse=True)
def reset_login_limiter():
    from app.auth import login_limiter

    login_limiter.reset()


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    """No LLM by default: answers come from the rule-based fallback. Tests can override."""
    monkeypatch.setattr(llm, "chat_json", lambda messages: None)


class FakeHit:
    def __init__(self, text: str, score: float = 0.9, document: str = "faq.pdf"):
        self.text, self.score, self.document = text, score, document


@pytest.fixture(autouse=True)
def knowledge_base(monkeypatch):
    """A tiny fake knowledge base: questions mentioning 'start' find one excerpt."""
    def search(db, query, k=None, min_score=None):
        return [FakeHit("The hackathon starts on 10 Dec at 9 AM in Hall A. Contact help@hack.org.")] if "start" in query.lower() else []
    monkeypatch.setattr(rag, "search", search)


@pytest.fixture
def wa(monkeypatch):
    fake = FakeWhatsApp()
    monkeypatch.setattr(whatsapp, "_post", fake.post)
    return fake


@pytest.fixture
def client(wa):
    c = TestClient(app)  # not used as a context manager: no lifespan (embedding model warm-up)
    token = c.post("/api/auth/login", json={"username": "admin", "password": "test-password-123"}).json()["access_token"]
    c.headers["Authorization"] = f"Bearer {token}"
    return c


class Chat:
    """Talks to the bot through the admin simulate endpoint (the same code path as the webhook)."""

    def __init__(self, client: TestClient, phone: str):
        self.client, self.phone = client, phone
        self.last: list[dict] = []

    def say(self, text: str = "", reply_id: str = "") -> list[dict]:
        r = self.client.post("/api/admin/simulate", json={"phone": self.phone, "text": text, "reply_id": reply_id})
        assert r.status_code == 200, r.text
        self.last = r.json()["messages"]
        return self.last

    def tap(self, title_part: str) -> list[dict]:
        button = next(b for m in self.last for b in m["buttons"] if title_part.lower() in b["title"].lower())
        return self.say(button["title"], button["id"])

    def mine(self) -> list[dict]:
        return [m for m in self.last if m["to"] == self.phone]

    def text(self) -> str:
        return "\n".join(m["text"] for m in self.mine())

    def register(self, name: str, email: str, student_id: str) -> None:
        self.say("hi")
        self.say(name)
        self.say(email)
        self.say(student_id)
        self.tap("Confirm")


@pytest.fixture
def chat(client):
    return lambda phone: Chat(client, phone)
