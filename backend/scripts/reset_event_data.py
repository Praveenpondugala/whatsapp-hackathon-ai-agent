"""Clear test data before a real event, keeping the setup.

DELETES   candidates (users) and their WhatsApp messages, every answer to question sets, all teams and
          teammates (with their feedback), announcements, send progress records, rate-limit counters, and
          registration templates that are not active.
KEEPS     every question set (sent sets go back to drafts, so they can be edited and sent fresh), the
          active registration template, problem statements, knowledge-base documents, and settings (app / event name,
          WhatsApp number, QR message, team-size rules, AI settings, go-live message).
RESETS    "Go Live" to not live and unlocks teams.

Shows what it would do and changes nothing unless run with --yes. Everything happens in one transaction:
if anything fails, nothing is changed.

Run on the server, from the folder with docker-compose.yml:
    # 1. back up (restore with: docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < backup.sql)
    docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > backup-before-reset.sql
    # 2. preview, then do it
    docker compose exec -T backend python - < backend/scripts/reset_event_data.py
    docker compose exec -T backend python - --yes < backend/scripts/reset_event_data.py
    # 3. restart the backend
    docker compose restart backend
"""

import json
import sys

from sqlalchemy import delete, func, select, update

from app.db import (
    Announcement, AppSetting, BroadcastJob, Document, Message, PollAnswer, ProblemStatement, QuestionSet,
    RateEvent, RegistrationTemplate, SessionLocal, Team, TeamMember, User,
)
from app.teams import LIVE_KEY, LOCK_ALL_KEY

apply = "--yes" in sys.argv[1:]


def count(db, model, *where):
    return db.scalar(select(func.count()).select_from(model).where(*where))


with SessionLocal() as db:
    active = db.scalars(select(RegistrationTemplate).where(RegistrationTemplate.is_active)).all()
    if len(active) != 1:
        sys.exit(
            f"Stopped: expected exactly 1 active registration template, found {len(active)}. "
            "Activate the one to keep on the Registration Template page, then run this again. Nothing was changed."
        )
    keep_tpl = active[0]
    sets = db.scalars(select(QuestionSet).order_by(QuestionSet.created_at)).all()

    print("WILL DELETE")
    print(f"  candidates (users) ........ {count(db, User)}")
    print(f"  WhatsApp messages ......... {count(db, Message)}")
    print(f"  answers to question sets .. {count(db, PollAnswer)}")
    print(f"  teams ..................... {count(db, Team)}")
    print(f"  teammates ................. {count(db, TeamMember)}")
    print(f"  announcements ............. {count(db, Announcement)}")
    print(f"  send progress records ..... {count(db, BroadcastJob)}")
    print(f"  rate-limit counters ....... {count(db, RateEvent)}")
    others = count(db, RegistrationTemplate, RegistrationTemplate.id != keep_tpl.id)
    print(f"  other registration templates {others}")
    print("WILL KEEP")
    print(f"  registration template: {keep_tpl.name!r} (active)")
    print(f"  question sets ({len(sets)}):")
    for s in sets:
        note = "  -> back to draft" if s.status == "sent" else ""
        print(f"    - {s.title or 'Untitled'!r} [{s.status}]{note}")
    print(f"  problem statements: {count(db, ProblemStatement)}")
    print(f"  knowledge-base documents: {count(db, Document)}")
    print("  settings (app / event name, WhatsApp number, QR message, team rules, AI settings)")
    print("WILL RESET: Go Live -> not live, teams -> unlocked")

    if not apply:
        print("\nPreview only: nothing was changed. Run again with --yes to do it.")
        sys.exit(0)

    # Children first (also correct where the database doesn't enforce ON DELETE CASCADE).
    db.execute(delete(PollAnswer))
    db.execute(delete(Message))
    db.execute(delete(TeamMember))
    db.execute(update(User).values(team_id=None))
    db.execute(delete(User))
    db.execute(delete(Team))
    db.execute(delete(Announcement))
    db.execute(delete(BroadcastJob))
    db.execute(delete(RateEvent))
    db.execute(delete(RegistrationTemplate).where(RegistrationTemplate.id != keep_tpl.id))
    db.execute(
        update(QuestionSet).where(QuestionSet.status == "sent")
        .values(status="draft", sent_at=None, releases_json="[]")
    )
    live = db.get(AppSetting, LIVE_KEY)
    if live is not None:  # keep the admin's go-live message, just not live
        state = json.loads(live.value) or {}
        live.value = json.dumps({**state, "live": False, "since": None})
    db.execute(delete(AppSetting).where(AppSetting.key == LOCK_ALL_KEY))
    db.commit()
    print("\nDone. Restart the backend so nothing from before is held in memory: docker compose restart backend")
