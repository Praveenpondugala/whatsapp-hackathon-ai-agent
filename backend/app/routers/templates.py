"""Registration templates: the questions and messages of phase 1 (exactly one is active)."""

import json

from fastapi import Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import app_settings, registration
from ..db import RegistrationTemplate, get_db
from ..schemas import PreviewIn, TemplateIn, TemplateOut
from . import admin_router

router = admin_router("templates")
PREVIEW_PHONE = "910000000000"


def _out(t: RegistrationTemplate) -> TemplateOut:
    cfg = registration.normalize_config(json.loads(t.config_json))
    return TemplateOut(id=t.id, name=t.name, is_active=t.is_active, config=cfg, updated_at=t.updated_at)


def _checked_config(raw: dict) -> dict:
    cfg = registration.normalize_config(raw)
    errors = registration.validate_config(cfg)
    if errors:
        raise HTTPException(400, " ".join(errors))
    return cfg


def _get(db: Session, template_id: int) -> RegistrationTemplate:
    t = db.get(RegistrationTemplate, template_id)
    if not t:
        raise HTTPException(404, "Template not found")
    return t


@router.get("/templates", response_model=list[TemplateOut])
def list_templates(db: Session = Depends(get_db)):
    return [_out(t) for t in db.scalars(select(RegistrationTemplate).order_by(RegistrationTemplate.id))]


@router.get("/templates/default")
def default_template():
    return registration.normalize_config(None)


@router.post("/templates", response_model=TemplateOut)
def create_template(body: TemplateIn, db: Session = Depends(get_db)):
    t = RegistrationTemplate(name=body.name.strip(), is_active=False, config_json=json.dumps(_checked_config(body.config)))
    db.add(t)
    db.commit()
    return _out(t)


@router.put("/templates/{template_id}", response_model=TemplateOut)
def update_template(template_id: int, body: TemplateIn, db: Session = Depends(get_db)):
    """People in the middle of registering with this template start over (their saved state no longer matches)."""
    t = _get(db, template_id)
    t.name = body.name.strip()
    t.config_json = json.dumps(_checked_config(body.config))
    db.commit()
    return _out(t)


@router.post("/templates/{template_id}/activate", response_model=TemplateOut)
def activate_template(template_id: int, active: bool = True, db: Session = Depends(get_db)):
    """Make this the only active template (or deactivate it, which closes registration)."""
    t = _get(db, template_id)
    if active:
        for other in db.scalars(select(RegistrationTemplate).where(RegistrationTemplate.is_active.is_(True))):
            other.is_active = False
    t.is_active = active
    db.commit()
    return _out(t)


@router.delete("/templates/{template_id}", status_code=204)
def delete_template(template_id: int, db: Session = Depends(get_db)):
    db.delete(_get(db, template_id))
    db.commit()


@router.post("/templates/preview")
def preview_template(body: PreviewIn, db: Session = Depends(get_db)):
    """Run the registration conversation without WhatsApp and without saving anything."""
    cfg = _checked_config(body.config)
    if body.state is None:
        r = registration.start(cfg, None, PREVIEW_PHONE, app_settings.event_name(db))
    else:
        r = registration.step(db, cfg, body.state, body.text, body.reply_id, None)
    return {"messages": r.messages, "state": r.state, "confirmed": r.confirmed}
