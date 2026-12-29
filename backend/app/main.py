"""FastAPI application: middleware, startup checks and routers (see app/routers/)."""

import asyncio
import logging
import re
import threading
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import update

from . import audit, inbox, jobs, rag, static_site
from .config import get_settings
from .db import Document, SessionLocal
from .routers import accounts, announcements, knowledge, problems, public, questions, teams, templates, users
from .workers import inbound_queue

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")
settings = get_settings()
REQUEST_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _check_configuration() -> None:
    for w in settings.security_warnings():
        log.warning("Configuration: %s", w)
    problems = settings.security_problems()
    if not problems:
        return
    if settings.is_production:
        raise RuntimeError("Refusing to start in production: " + "; ".join(problems))
    for p in problems:
        log.warning("Insecure configuration (fine for local development, not for production): %s", p)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Schema is managed by Alembic (`alembic upgrade head` runs on container start).
    _check_configuration()
    # Uploads are processed in memory by this process, so any left "processing" by a restart can't resume.
    with SessionLocal() as db:
        db.execute(
            update(Document)
            .where(Document.status == "processing")
            .values(status="failed", error="Interrupted by a server restart. Re-index it, or upload it again.")
        )
        db.commit()
    jobs.mark_interrupted()  # broadcasts a previous process was running can't resume
    inbox.replay()  # messages acknowledged but not handled before the last stop
    threading.Thread(target=rag.warm_up, daemon=True).start()  # load the embedding model early
    yield
    # Finish webhook messages already acknowledged to Meta before the process exits (e.g. on redeploy).
    await asyncio.to_thread(inbound_queue.shutdown)


app = FastAPI(
    title=settings.app_name,
    lifespan=lifespan,
    # Interactive API docs only outside production.
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None,
    openapi_url=None if settings.is_production else "/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    """Request id for log correlation, timing and basic security headers."""
    # A client-supplied id is echoed into logs and the response, so only short, plain ones are accepted.
    request_id = request.headers.get("X-Request-ID", "")
    if not REQUEST_ID_RE.fullmatch(request_id):
        request_id = uuid.uuid4().hex[:12]
    start = time.perf_counter()
    response = await call_next(request)
    ms = (time.perf_counter() - start) * 1000
    if audit.wanted(request, response.status_code):
        await asyncio.to_thread(audit.record, request.state.actor, f"{request.method} {request.url.path}",
                                response.status_code, audit.client_ip(request))
    response.headers["X-Request-ID"] = request_id
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if STATIC_SITE:
        static_site.add_page_headers(response, request.url.path)
    if request.url.path.startswith("/api/") and response.status_code >= 500:
        log.error("%s %s -> %s (%.0f ms) [%s]", request.method, request.url.path, response.status_code, ms, request_id)
    return response


for module in (public, users, accounts, templates, teams, problems, questions, announcements, knowledge):
    app.include_router(module.router)

# Single-container deployments: the backend serves the built dashboard too. Mounted last, so every API route wins.
STATIC_SITE = bool(settings.static_dir) and static_site.mount(app, settings.static_dir)
