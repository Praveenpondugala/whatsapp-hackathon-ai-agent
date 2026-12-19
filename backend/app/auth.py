"""Dashboard authentication and roles, with stateless JWT bearer tokens.

Accounts: the owner from the environment (ADMIN_USERNAME / ADMIN_PASSWORD, always an admin) plus accounts
admins add (admin_accounts). Roles:
- admin: everything;
- judge: sees teams and problem statements, and writes / sends team feedback (JUDGE_ROUTES), nothing else;
- demo (only when DEMO_MODE is on): reads every page except accounts and the audit log, and may use the Test
  Bot and RAG playground (DEMO_ACTIONS, limited per client IP). It can never change anything else.
A deleted account, or one whose role changed, loses access at its next request.
"""

import hashlib
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import timedelta

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

from .config import get_settings
from .db import AdminAccount, SessionLocal, utcnow

_bearer = HTTPBearer(auto_error=False)
ALGORITHM = "HS256"
ADMIN, JUDGE, DEMO = "admin", "judge", "demo"
# (method, route path) a judge may call
JUDGE_ROUTES = {
    ("GET", "/api/admin/settings"),  # app name for the dashboard header
    ("GET", "/api/admin/teams"),
    ("GET", "/api/admin/teams/export"),  # Teams page download (same data as /teams)
    ("GET", "/api/admin/teams/lock"),  # read by the Teams page
    ("GET", "/api/admin/problem-statements"),
    ("GET", "/api/admin/jobs/{job_id}"),  # progress of a feedback send
    ("PUT", "/api/admin/teams/{team_id}/feedback"),
    ("POST", "/api/admin/teams/{team_id}/feedback/send"),
}
# What the public demo role may do besides reading (GET) any page.
DEMO_DENIED_GETS = {"/api/admin/accounts", "/api/admin/audit", "/api/admin/users/export"}
DEMO_ACTIONS = {
    ("POST", "/api/admin/simulate"),  # Test Bot
    ("POST", "/api/admin/rag/query"),  # RAG playground
    ("POST", "/api/admin/audience/count"),  # read-only count shown while composing a send
    ("POST", "/api/admin/templates/preview"),  # preview of a registration template
}
# The expensive ones (they call the LLM / write test participants) are limited per client IP.
DEMO_LIMITED = {"/api/admin/simulate", "/api/admin/rag/query"}
_SCRYPT = {"n": 2**14, "r": 8, "p": 1}  # ~16 MB and ~50 ms per hash


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"scrypt${salt.hex()}${digest.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
        return _same(hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), **_SCRYPT).hex(), digest)
    except ValueError:
        return False


def _same(a: str, b: str) -> bool:
    # compare_digest on bytes works for any characters (str arguments must be ASCII).
    return secrets.compare_digest(a.encode(), b.encode())


def is_owner(username: str) -> bool:
    return _same(username, get_settings().admin_username)


def _account_role(username: str) -> str | None:
    with SessionLocal() as db:
        return db.scalar(select(AdminAccount.role).where(AdminAccount.username == username))


def authenticate(username: str, password: str) -> str | None:
    """The account's role if the credentials are right, else None."""
    s = get_settings()
    # Evaluate both so the response time doesn't reveal whether the username was right.
    user_ok = _same(username, s.admin_username)
    pass_ok = _same(password, s.admin_password)
    if user_ok:
        return ADMIN if pass_ok else None
    if s.demo_mode and _same(username, s.demo_username):
        return DEMO if _same(password, s.demo_password) else None
    with SessionLocal() as db:
        account = db.scalar(select(AdminAccount).where(AdminAccount.username == username))
    if account is None:
        hash_password(password)  # same work as a real check, so timing doesn't reveal which usernames exist
        return None
    return account.role if _verify_password(password, account.password_hash) else None


def create_token(username: str, role: str = ADMIN) -> str:
    s = get_settings()
    payload = {"sub": username, "role": role, "iat": utcnow(), "exp": utcnow() + timedelta(minutes=s.jwt_expire_minutes)}
    return jwt.encode(payload, s.jwt_secret, algorithm=ALGORITHM)


def require_admin(request: Request, creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> str:
    """A valid session whose role may call this route. The username is kept for the audit log."""
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing token")
    try:
        payload = jwt.decode(creds.credentials, get_settings().jwt_secret, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from None
    username, role = payload["sub"], payload.get("role", ADMIN)
    s = get_settings()
    if role == DEMO:
        # A demo token is only valid while demo mode is on and the name is the demo account's.
        if not (s.demo_mode and _same(username, s.demo_username)):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "The demo is not available. Sign in again.")
    elif not is_owner(username) and _account_role(username) != role:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This account was removed or changed. Sign in again.")
    request.state.actor = username
    route = request.scope.get("route")
    key = (request.method, getattr(route, "path", ""))
    if role == DEMO:
        if not demo_may(*key):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "This is a read-only demo. Run it yourself to change data.")
        if key[1] in DEMO_LIMITED:
            demo_limiter.hit(request)
    elif role != ADMIN and key not in JUDGE_ROUTES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins can do this")
    return username


def demo_may(method: str, path: str) -> bool:
    """The demo role reads everything except DEMO_DENIED_GETS, plus the DEMO_ACTIONS."""
    if method == "GET":
        return path not in DEMO_DENIED_GETS
    return (method, path) in DEMO_ACTIONS


class LoginLimiter:
    """Failed logins per client IP in a sliding window (in memory: per backend process)."""

    def __init__(self):
        self._failures: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _recent(self, key: str, window: float) -> deque:
        q = self._failures[key]
        while q and q[0] < time.monotonic() - window:
            q.popleft()
        return q

    def check(self, request: Request) -> None:
        s = get_settings()
        key = request.client.host if request.client else "unknown"
        with self._lock:
            if len(self._recent(key, s.login_window_minutes * 60)) >= s.login_max_attempts:
                raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed sign-in attempts. Try again in a few minutes.")

    def failed(self, request: Request) -> None:
        key = request.client.host if request.client else "unknown"
        with self._lock:
            self._failures[key].append(time.monotonic())

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()


login_limiter = LoginLimiter()


class DemoLimiter:
    """Test Bot messages and playground queries per client IP in a sliding window (in memory, per process).

    Each one can be a paid LLM call, so a public demo caps how many one visitor can make.
    """

    def __init__(self):
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, request: Request) -> None:
        s = get_settings()
        key = request.client.host if request.client else "unknown"
        now, window = time.monotonic(), s.demo_window_minutes * 60
        with self._lock:
            q = self._hits[key]
            while q and q[0] < now - window:
                q.popleft()
            if len(q) >= s.demo_actions_per_window:
                raise HTTPException(
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    f"The demo allows {s.demo_actions_per_window} chat messages and questions every "
                    f"{s.demo_window_minutes} minutes. Please wait a little.",
                )
            q.append(now)
            if len(self._hits) > 5000:  # forget visitors with nothing recent, so the table can't grow forever
                for k in [k for k, v in self._hits.items() if not v or v[-1] < now - window]:
                    del self._hits[k]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


demo_limiter = DemoLimiter()
