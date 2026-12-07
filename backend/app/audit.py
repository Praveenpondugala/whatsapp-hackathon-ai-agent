"""Audit log: who changed what from the dashboard (audit_events), and sign-ins."""

from fastapi import Request

from .db import AuditEvent, SessionLocal

CHANGES = ("POST", "PUT", "PATCH", "DELETE")
SIGN_IN, SIGN_IN_FAILED = "sign in", "sign in failed"  # actions recorded at login
KINDS = ("all", "changes", "sign_ins", "failed_sign_ins")  # audit log filter
NOT_AUDITED = {"/api/admin/simulate", "/api/admin/rag/query"}  # Test Bot / playground: they change nothing real


def record(actor: str, action: str, status: int | None, ip: str | None) -> None:
    with SessionLocal() as db:
        db.add(AuditEvent(actor=actor[:64], action=action[:255], status=status, ip=ip))
        db.commit()


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def wanted(request: Request, status: int) -> bool:
    """A successful change made through an admin route by a signed-in account."""
    return (request.method in CHANGES and request.url.path.startswith("/api/admin/")
            and request.url.path not in NOT_AUDITED and status < 400 and hasattr(request.state, "actor"))
