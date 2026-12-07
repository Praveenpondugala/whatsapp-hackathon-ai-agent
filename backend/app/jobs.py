"""Admin sends to many participants, run in the background with progress (broadcast_jobs table).

The request that starts a send returns at once with the job; the dashboard polls GET /api/admin/jobs/{id}.
A job left "running" by a restart can't resume (its thread is gone) and is marked "interrupted" at startup;
nothing is lost for participants already done, and sends are safe to repeat (answered / queued questions
are skipped).
"""

import json
import logging
import secrets
import threading
from collections.abc import Callable

from sqlalchemy import select, update

from . import outbound
from .config import get_settings
from .db import BroadcastJob, SessionLocal, utcnow

log = logging.getLogger(__name__)

PROGRESS_EVERY = 10  # participants between progress writes to the database
RUNNING, DONE, FAILED, INTERRUPTED = "running", "done", "failed", "interrupted"
# What a job sends (broadcast_jobs.kind)
QUESTIONS, RELEASE, GO_LIVE, REMIND, ANNOUNCEMENT = "questions", "release", "go_live", "remind", "announcement"
PROBLEM_ASK = "problem_ask"


def to_dict(job: BroadcastJob) -> dict:
    """The job for the API: progress plus, once finished, the outbound.summarize counts at the top level."""
    return {
        "id": job.id, "kind": job.kind, "label": job.label, "status": job.status,
        "total": job.total, "done": job.done, "error": job.error,
        "created_at": job.created_at, "finished_at": job.finished_at,
        **json.loads(job.result_json or "{}"),
    }


def get(job_id: str) -> dict | None:
    with SessionLocal() as db:
        job = db.get(BroadcastJob, job_id)
        return to_dict(job) if job else None


def recent(limit: int) -> list[dict]:
    with SessionLocal() as db:
        return [to_dict(j) for j in db.scalars(select(BroadcastJob).order_by(BroadcastJob.created_at.desc()).limit(limit))]


def _update(job_id: str, **values) -> None:
    with SessionLocal() as db:
        db.execute(update(BroadcastJob).where(BroadcastJob.id == job_id).values(**values))
        db.commit()


def start(kind: str, label: str, user_ids: list[int], send_one: Callable[[int], str],
          finish: Callable[[list, list], dict] = outbound.summarize) -> dict:
    """Run send_one(user_id) for every participant (outbound.fan_out) and store finish(user_ids, results).
    In the background unless BACKGROUND_JOBS is off (tests), when it finishes before returning."""
    job_id = secrets.token_hex(8)
    with SessionLocal() as db:
        db.add(BroadcastJob(id=job_id, kind=kind, label=label[:200], status=RUNNING, total=len(user_ids)))
        db.commit()

    def run() -> None:
        done, lock = [0], threading.Lock()

        def progress() -> None:
            with lock:
                done[0] += 1
                n = done[0]
            if n % PROGRESS_EVERY == 0:
                _update(job_id, done=n)

        try:
            results = outbound.fan_out(user_ids, send_one, on_done=progress)
            _update(job_id, status=DONE, done=len(user_ids), result_json=json.dumps(finish(user_ids, results)),
                    finished_at=utcnow())
        except Exception as exc:  # noqa: BLE001 - recorded on the job for the admin
            log.exception("broadcast job %s (%s) failed", job_id, kind)
            _update(job_id, status=FAILED, error=str(exc)[:500], finished_at=utcnow())

    if get_settings().background_jobs:
        threading.Thread(target=run, name=f"job-{kind}", daemon=True).start()
    else:
        run()
    return get(job_id)


def mark_interrupted() -> None:
    """At startup: jobs a previous process was running can't continue."""
    with SessionLocal() as db:
        db.execute(update(BroadcastJob).where(BroadcastJob.status == RUNNING)
                   .values(status=INTERRUPTED, error="Stopped by a server restart. Send again to reach anyone missed.",
                           finished_at=utcnow()))
        db.commit()
