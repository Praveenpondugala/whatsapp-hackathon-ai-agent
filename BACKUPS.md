# Backups and restore

Everything that matters is in Postgres: participants, chats, teams, answers, question sets, announcements, documents (with their extracted text) and settings. The `dbdata` Docker volume holds it. Nothing else needs backing up: the containers are rebuilt from the repository, and `.env` holds your secrets (keep a copy of it in a password manager, not with the backups).

## Take a backup
```bash
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > backup-$(date +%Y%m%d-%H%M).dump
```
`-Fc` is Postgres's compressed custom format. The dump is consistent even while the bot is running.

## Schedule it
During the event, back up at least hourly and keep a few days. For example, with cron on the host:
```cron
0 * * * * cd /path/to/whatsapp-hackathon-ai-agent && docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > /backups/hackathon-$(date +\%Y\%m\%d-\%H\%M).dump && find /backups -name 'hackathon-*.dump' -mtime +7 -delete
```
Copy the backups off the server as well (object storage, another machine). A backup on the same disk doesn't survive losing that disk.

## Restore
1. Stop the backend so nothing writes during the restore: `docker compose stop backend`
2. Restore, replacing the current data:
   ```bash
   docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < backup-YYYYMMDD-HHMM.dump
   ```
3. Start the backend: `docker compose start backend`. It applies any newer migrations on start (`alembic upgrade head`).

## Test the restore
A backup you haven't restored is a guess. Before the event, restore the latest dump into a throwaway database and check the counts:
```bash
docker compose exec db createdb -U app restore_check
docker compose exec -T db pg_restore -U app -d restore_check --no-owner < backup-YYYYMMDD-HHMM.dump
docker compose exec db psql -U app -d restore_check -c "select count(*) from users; select count(*) from messages;"
docker compose exec db dropdb -U app restore_check
```

## Notes
- Don't run `docker compose down -v`: `-v` deletes the `dbdata` volume.
- Exports from the dashboard (participants CSV, responses) are handy reports, but they are not backups.
