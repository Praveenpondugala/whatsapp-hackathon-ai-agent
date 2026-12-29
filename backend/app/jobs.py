"""Admin sends to many participants, run in the background with progress (broadcast_jobs table).

The request that starts a send returns at once with the job; the dashboard polls GET /api/admin/jobs/{id}.
A job saves what it sends (spec_json) and one row per participant (broadcast_recipients), so a job cut short
by a restart carries on at the next start with the participants not reached yet. Whoever was being sent to at
that moment is not repeated (they may already have the message) and is counted as "unconfirmed".
Jobs older than RESUME_WITHIN are marked "interrupted" instead. Assumes one server process (start.sh's default).
"""

import json
import logging
import secrets
import threading
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import delete, insert, select, update

from . import outbound
from .config import get_settings
from .db import BroadcastJob, BroadcastRecipient, SessionLocal, utcnow

log = logging.getLogger(__name__)

PROGRESS_EVERY = 10  # participants between progress writes to the database
RUNNING, DONE, FAILED, INTERRUPTED = "running", "done", "failed", "interrupted"
# What a job sends (broadcast_jobs.kind)
QUESTIONS, RELEASE, GO_LIVE, REMIND, ANNOUNCEMENT = "questions", "release", "go_live", "remind", "announcement"
PROBLEM_ASK = "problem_ask"

SENDING = "sending"  # recipient claimed, result not saved yet
RESUME_WITHIN = timedelta(hours=24)  # an older job is not worth sending late

# name -> factory(params) returning (send_one(user_id) -> outcome, finish(user_ids, outcomes) -> dict)
_SENDERS: dict[str, Callable] = {}


def sender(name: str):
    """Register how to send one kind of job. A factory, so a restarted server can rebuild it from params."""
    def register(factory: Callable) -> Callable:
        _SENDERS[name] = factory
        return factory
    return register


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


def start(kind: str, label: str, user_ids: list[int], task: str, params: dict) -> dict:
    """Send to every participant with the sender registered as `task`, and store its counts on the job.
    In the background unless BACKGROUND_JOBS is off (tests), when it finishes before returning."""
    job_id = secrets.token_hex(8)
    spec = json.dumps({"task": task, "params": params})
    with SessionLocal() as db:
        db.add(BroadcastJob(id=job_id, kind=kind, label=label[:200], status=RUNNING, total=len(user_ids), spec_json=spec))
        db.flush()
        if user_ids:
            db.execute(insert(BroadcastRecipient), [{"job_id": job_id, "user_id": uid} for uid in user_ids])
        db.commit()
    _launch(job_id, kind, spec)
    return get(job_id)


def _set_outcome(job_id: str, user_id: int, outcome: str) -> None:
    with SessionLocal() as db:
        db.execute(update(BroadcastRecipient)
                   .where(BroadcastRecipient.job_id == job_id, BroadcastRecipient.user_id == user_id)
                   .values(outcome=outcome))
        db.commit()


def _recipients(job_id: str) -> list[tuple[int, str | None]]:
    with SessionLocal() as db:
        rows = db.execute(select(BroadcastRecipient.user_id, BroadcastRecipient.outcome)
                          .where(BroadcastRecipient.job_id == job_id).order_by(BroadcastRecipient.id))
        return [(uid, outcome) for uid, outcome in rows]


def _close(job_id: str, **values) -> None:
    """Record the end of a job; its recipient rows are no longer needed."""
    with SessionLocal() as db:
        db.execute(delete(BroadcastRecipient).where(BroadcastRecipient.job_id == job_id))
        db.execute(update(BroadcastJob).where(BroadcastJob.id == job_id).values(finished_at=utcnow(), **values))
        db.commit()


def _launch(job_id: str, kind: str, spec: str) -> None:
    def run() -> None:
        try:
            data = json.loads(spec)
            send_one, finish = _SENDERS[data["task"]](data["params"])
            rows = _recipients(job_id)
            waiting = [uid for uid, outcome in rows if outcome is None]
            done, lock = [len(rows) - len(waiting)], threading.Lock()

            def one(uid: int) -> None:
                _set_outcome(job_id, uid, SENDING)
                outcome = outbound.FAILED
                try:
                    outcome = send_one(uid) or outbound.FAILED
                finally:
                    _set_outcome(job_id, uid, outcome)

            def progress() -> None:
                with lock:
                    done[0] += 1
                    n = done[0]
                if n % PROGRESS_EVERY == 0:
                    _update(job_id, done=n)

            outbound.fan_out(waiting, one, on_done=progress)
            rows = _recipients(job_id)
            user_ids = [uid for uid, _ in rows]
            unconfirmed = sum(1 for _, outcome in rows if outcome == SENDING)
            # Unconfirmed ones count as failed, so the admin sees them.
            outcomes = [outbound.FAILED if outcome in (None, SENDING) else outcome for _, outcome in rows]
            result = finish(user_ids, outcomes)
            if unconfirmed:
                result["unconfirmed"] = unconfirmed
            _close(job_id, status=DONE, done=len(user_ids), result_json=json.dumps(result))
        except Exception as exc:  # noqa: BLE001 - recorded on the job for the admin
            log.exception("broadcast job %s (%s) failed", job_id, kind)
            _close(job_id, status=FAILED, error=str(exc)[:500])

    if get_settings().background_jobs:
        threading.Thread(target=run, name=f"job-{kind}", daemon=True).start()
    else:
        run()


def resume() -> None:
    """At startup: carry on with the jobs a previous process was running."""
    with SessionLocal() as db:
        running = [(j.id, j.kind, j.spec_json, j.created_at)
                   for j in db.scalars(select(BroadcastJob).where(BroadcastJob.status == RUNNING))]
    for job_id, kind, spec, created_at in running:
        age = utcnow() - (created_at if created_at.tzinfo else created_at.replace(tzinfo=utcnow().tzinfo))
        if spec and age < RESUME_WITHIN:
            log.info("resuming broadcast job %s (%s)", job_id, kind)
            _launch(job_id, kind, spec)
        else:
            _close(job_id, status=INTERRUPTED,
                   error="Stopped by a server restart. Send again to reach anyone missed.")
