"""Dashboard accounts (admins and judges) and the audit log. Admins only."""

from fastapi import Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import audit
from ..auth import hash_password, is_owner
from ..db import AdminAccount, AuditEvent, get_db
from ..schemas import AUDIT_PAGE_DEFAULT, AUDIT_PAGE_MAX, AccountIn, AccountOut, AuditPage
from . import admin_router
from .users import commit_unique

router = admin_router("accounts")
SIGN_INS = (audit.SIGN_IN, audit.SIGN_IN_FAILED)


@router.get("/accounts", response_model=list[AccountOut])
def list_accounts(db: Session = Depends(get_db)):
    return db.scalars(select(AdminAccount).order_by(AdminAccount.username)).all()


@router.post("/accounts", response_model=AccountOut, status_code=201)
def add_account(body: AccountIn, db: Session = Depends(get_db)):
    if is_owner(body.username):
        raise HTTPException(409, "That username is already used")
    account = AdminAccount(username=body.username, password_hash=hash_password(body.password), role=body.role)
    db.add(account)
    commit_unique(db, "That username")
    return account


@router.delete("/accounts/{account_id}", status_code=204)
def delete_account(account_id: int, db: Session = Depends(get_db)):
    account = db.get(AdminAccount, account_id)
    if account is None:
        raise HTTPException(404, "Account not found")
    db.delete(account)
    db.commit()


@router.get("/audit", response_model=AuditPage)
def audit_log(
    limit: int = Query(AUDIT_PAGE_DEFAULT, ge=1, le=AUDIT_PAGE_MAX),
    offset: int = Query(0, ge=0),
    actor: str | None = Query(None, max_length=64),
    kind: str = Query("all", pattern="^(" + "|".join(audit.KINDS) + ")$"),
    search: str | None = Query(None, max_length=200),
    db: Session = Depends(get_db),
):
    """One page of the audit log, newest first, filtered by who, kind of event and text in the action."""
    filters = []
    if actor:
        filters.append(AuditEvent.actor == actor)
    if kind == "changes":
        filters.append(AuditEvent.action.not_in(SIGN_INS))
    elif kind == "sign_ins":
        filters.append(AuditEvent.action == audit.SIGN_IN)
    elif kind == "failed_sign_ins":
        filters.append(AuditEvent.action == audit.SIGN_IN_FAILED)
    if search and search.strip():
        filters.append(AuditEvent.action.ilike(f"%{search.strip()}%"))
    return {
        "items": db.scalars(select(AuditEvent).where(*filters).order_by(AuditEvent.id.desc()).limit(limit).offset(offset)).all(),
        "total": db.scalar(select(func.count(AuditEvent.id)).where(*filters)) or 0,
        "actors": db.scalars(select(AuditEvent.actor).distinct().order_by(AuditEvent.actor)).all(),
    }
