"""Announcements to chosen participants, audience previews and broadcast job progress."""

import json

from fastapi import Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import announcements, audience, jobs, outbound
from ..db import Announcement, SessionLocal, User, get_db
from ..inbound import Outbox, user_lock
from ..schemas import AnnouncementIn, AudienceIn
from . import admin_router, require_whatsapp

router = admin_router("announcements")

HISTORY_LIMIT = 50
LABEL_CHARS = 80  # of the message's first line, in the job label


@router.post("/audience/count")
def audience_count(body: AudienceIn, db: Session = Depends(get_db)):
    """How many registered participants a send to this audience would reach (shown before sending)."""
    user_ids = audience.resolve(db, body)
    return {"count": len(user_ids), "opted_out": len(user_ids) - len(audience.without_opted_out(db, user_ids)),
            "label": audience.describe(body)}


@jobs.sender("announcement")
def _announcement_sender(params: dict):
    ann_id, optional = params["announcement_id"], params["optional"]

    def send_to(uid: int) -> str:
        with SessionLocal() as wdb:
            ann_row = wdb.get(Announcement, ann_id)
            with user_lock(wdb, uid):
                u = wdb.get(User, uid)
                if u is None or ann_row is None:
                    return outbound.FAILED
                if optional and u.opted_out_at is not None:
                    return outbound.SKIPPED  # sent "stop updates" since the job was started
                in_window = outbound.in_service_window(wdb, uid)
                if not in_window and outbound.reengagement_template():
                    announcements.keep_pending(u, ann_id)
                    wdb.commit()
                    return outbound.send_reengagement(wdb, u)
            if announcements.send(wdb, u, ann_row, Outbox(bulk=True)):
                return outbound.SENT if in_window else outbound.OUTSIDE_WINDOW
            with user_lock(wdb, uid):
                wdb.refresh(u)
                announcements.keep_pending(u, ann_id)  # delivered when they next message us
                wdb.commit()
            return outbound.FAILED

    return send_to, outbound.summarize


def broadcast(db: Session, text: str, to: AudienceIn, label: str | None = None, optional: bool = False) -> dict:
    """Send a message to the audience in the background and return its job (also used for team feedback).
    Participants outside their 24-hour window get the re-engagement template (if configured) and the
    message when they reply; a dropped message is delivered when they next message us.
    optional: a general announcement, so participants who sent "stop updates" are left out."""
    require_whatsapp()
    user_ids = audience.resolve(db, to)
    if optional:
        user_ids = audience.without_opted_out(db, user_ids)
    if not user_ids:
        raise HTTPException(400, "Nobody registered matches this audience")
    ann = Announcement(text=text.strip(), audience_json=to.model_dump_json())
    db.add(ann)
    db.commit()
    ann_id = ann.id

    label = label or f"“{ann.text.splitlines()[0][:LABEL_CHARS]}” to {audience.describe(to)}"
    job = jobs.start(jobs.ANNOUNCEMENT, label, user_ids, "announcement",
                     {"announcement_id": ann_id, "optional": optional})
    ann.job_id = job["id"]
    db.commit()
    return job


@router.post("/announcements", status_code=202)
def send_announcement(body: AnnouncementIn, db: Session = Depends(get_db)):
    """Send an announcement in the background; poll the returned job for progress."""
    return broadcast(db, body.text, body.audience, optional=True)


@router.get("/announcements")
def list_announcements(db: Session = Depends(get_db)):
    """Recent announcements, newest first, with how their send went."""
    rows = db.scalars(select(Announcement).order_by(Announcement.id.desc()).limit(HISTORY_LIMIT)).all()
    return [
        {"id": a.id, "text": a.text, "audience": json.loads(a.audience_json), "created_at": a.created_at,
         "job": jobs.get(a.job_id) if a.job_id else None}
        for a in rows
    ]


@router.get("/jobs")
def list_jobs(limit: int = Query(20, ge=1, le=100)):
    return jobs.recent(limit)


@router.get("/jobs/{job_id}")
def get_job(job_id: str):
    if (job := jobs.get(job_id)) is None:
        raise HTTPException(404, "Job not found")
    return job
