"""Runtime settings that admins change in the dashboard, stored as JSON in the app_settings table.

Each group (RAG parameters, team size, branding, go-live state) declares its keys and defaults; values
saved in the database override the defaults from config.py / environment variables.
"""

import json

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .db import AppSetting


def load(db: Session, defaults: dict) -> dict:
    values = dict(defaults)
    # populate_existing: always the latest saved value, even if this session read the row before
    # (an admin can lock teams / go live while a participant's message is being processed).
    q = select(AppSetting).where(AppSetting.key.in_(list(defaults))).execution_options(populate_existing=True)
    for row in db.scalars(q):
        values[row.key] = json.loads(row.value)
    return values


def save(db: Session, values: dict, allowed: set[str] | None = None, commit: bool = True) -> None:
    for key, value in values.items():
        if allowed is not None and key not in allowed:
            continue
        row = db.get(AppSetting, key)
        if row is None:
            db.add(AppSetting(key=key, value=json.dumps(value)))
        else:
            row.value = json.dumps(value)
    if commit:
        db.commit()


def reset(db: Session, keys) -> None:
    db.execute(delete(AppSetting).where(AppSetting.key.in_(list(keys))))
    db.commit()


def get_one(db: Session, key: str, default=None):
    row = db.get(AppSetting, key, populate_existing=True)
    return json.loads(row.value) if row else default
