# Turnout

**Event registration and engagement on WhatsApp.**

[![CI](https://github.com/Praveenpondugala/whatsapp-hackathon-ai-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Praveenpondugala/whatsapp-hackathon-ai-agent/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

An AI agent that runs an event over WhatsApp, with a React dashboard for the organisers. It started with hackathons, and teams and problem statements are built in. Participants register, form teams, pick problem statements, answer surveys and ask questions about the event, all in a chat. Organisers manage everything from one dashboard.

I built it to handle a real event of around 250 participants messaging at once, so it covers the unglamorous parts too: rate limits, retries, role-based access, an audit log and CI.

## Features
- **Conversational registration:** the bot collects name and email and moves people on to team creation or joining. Teams use 6-digit join codes, and repeated wrong guesses lock the participant out.
- **Document Q&A (RAG):** organisers upload PDF, DOCX, TXT, MD or CSV files. Answers come only from retrieved excerpts (pgvector, local `fastembed` embeddings), with sources shown, plus a playground that exposes scores, timings and the exact prompt.
- **LLM fallback chain:** Anthropic, then OpenAI, then Groq, then a rule-based flow, with deadlines and a per-provider circuit breaker, so the bot keeps answering when a provider is down.
- **Problem statements:** admins assign them, or teams pick or propose their own, with approval and per-problem team limits.
- **Question sets and announcements:** surveys with buttons, lists and multi-select, and broadcasts to chosen audiences (everyone, one team, people without a team, people who haven't answered), sent as background jobs with live progress.
- **Judging and leaderboard:** team feedback and scores are sent back over WhatsApp.
- **Admin dashboard:** charts, a participants list, a responses view, templates and settings. Admin and judge roles are checked on the server, and every action is written to an audit log.
- **Operations:** database-backed rate limits, a trusted-proxy allow-list, security headers, CSV formula neutralising, Alembic migrations tested on Postgres in CI, and a read-only [public demo mode](#public-demo).

## Architecture

```
WhatsApp user ──► Meta Cloud API ──► POST /webhook (FastAPI) ──► Agent ──► Postgres + pgvector
                                                                  │  ▲
                                                                  │  └── top matching document chunks
                          Anthropic ─(fails)─► OpenAI ─(fails)─► Groq ─(fails)─► rule-based flow
React admin (nginx :3000) ──/api──► FastAPI (:8000)   (upload PDF/DOCX/TXT/MD/CSV → chunk → embed)
```

## Stack
- **Backend:** FastAPI, SQLAlchemy, Alembic, Postgres with **pgvector**
- **LLM:** Anthropic (Claude) first, then OpenAI, then Groq (running OpenAI's open-weight `gpt-oss-120b`). If all fail or no keys are set, a built-in rule-based flow takes over, so the bot still works.
- **Embeddings:** [fastembed](https://github.com/qdrant/fastembed) running `BAAI/bge-small-en-v1.5` locally inside the backend container. No API key is needed, and the model is baked into the image.
- **Frontend:** React (Vite), served by nginx
- **Docker Compose** runs everything

## Quick start

```bash
cp .env.example .env      # fill in keys (all optional for a local demo)
docker compose up --build
```

- Admin dashboard: http://localhost:3000. Log in with `ADMIN_USERNAME` / `ADMIN_PASSWORD`.
- API docs: http://localhost:8000/docs

The dashboard has a **Test the bot** panel. You can try registration and document Q&A there without setting up WhatsApp.

## Knowledge base (RAG)
1. In the dashboard, open the **Knowledge base** tab and drop in files: PDF, DOCX, TXT, MD or CSV, up to 20 MB each.
2. Each file is indexed in the background: text extraction, then chunking, then local embeddings, then storage in pgvector. The status changes from *Indexing…* to *Ready*. Click **Chunks** on a document to see exactly how it was split.
3. When a message comes in, the agent retrieves the top-K most similar chunks above the score cutoff and gives them to the LLM. The LLM is told to answer **only** from those excerpts and to say so when the answer isn't there.
4. Each bot reply records which documents it used. You can see them in the chat history and the test panel (📄 filename).

### RAG settings (editable in the UI)
The **RAG settings** panel on the Knowledge base tab changes these values at runtime. They are stored in the `app_settings` table and override the defaults in `backend/app/config.py` and `.env`:

| Setting | Default | Effect |
|---|---|---|
| Top K | 4 | Chunks retrieved for each question |
| Min score | 0.4 | Cosine-similarity cutoff for giving a chunk to the LLM |
| Fallback min score | 0.6 | Cutoff for replying with a raw excerpt when no LLM is available |
| Chunk size | 500 chars | Applies to new uploads and re-indexing |
| Chunk overlap | 100 chars | Applies to new uploads and re-indexing |

Retrieval settings take effect immediately. After changing chunk settings, documents indexed with the old values are marked **Outdated**; click **Re-index now** to rebuild them from their stored text. Documents uploaded before re-indexing was supported show as *legacy* and must be uploaded again to be re-indexable.

Why the cutoff is permissive: with `bge-small`, chunks that contain the answer scored as low as ~0.40 in testing, while unrelated questions reached ~0.49. A strict cutoff silently drops real answers. A low one only passes some extra context, which the LLM is told to ignore.

### RAG playground
The **RAG playground** tests retrieval and generation on their own, without the registration flow and without saving anything. For each query it shows:
- every top-K chunk with its similarity score, a score bar with the cutoff marked, its document and chunk number, and whether it was **used** or fell **below the cutoff**
- the generated answer, the provider, and the sources the LLM cited
- timings for embedding, vector search, the LLM call and the total
- the exact prompt sent to the LLM

You can override Top K and Min score for a single query to try values before saving them.

Notes:
- Scanned PDFs (images with no text layer) fail with a clear error. Run them through OCR first.
- Changing `EMBEDDING_MODEL` to a model with a different vector size needs a migration for `document_chunks.embedding`, plus re-uploading all documents.

## Connecting WhatsApp (Meta Cloud API)

1. Create an app at https://developers.facebook.com, then add the **WhatsApp** product.
2. Copy the **temporary access token** and the **Phone number ID** into `.env` as `WHATSAPP_TOKEN` and `WHATSAPP_PHONE_NUMBER_ID`.
3. Expose the backend publicly, for example `ngrok http 8000`.
4. In WhatsApp → Configuration → Webhook, set:
   - Callback URL: `https://<your-ngrok-domain>/webhook`
   - Verify token: the value of `WHATSAPP_VERIFY_TOKEN`
   - Subscribe to the **messages** field.
5. Add your phone number as a test recipient, then send "hi" to the business number.

Optional: set `WHATSAPP_APP_SECRET` to verify the `X-Hub-Signature-256` header on webhook calls.

## How the WhatsApp flow works

**Phase 1: registration (individual).** Everyone registers on their own by scanning the QR code (Dashboard) or messaging the number. The active *Registration Template* asks for name, email and student ID, shows a summary with Confirm / Edit / Cancel buttons, and replies "Thanks for registering". The questions and messages can be edited on the Registration Template page. Its team section is off by default.

**Phase 2: team formation (after going live).** On the **Go Live** page, the admin taps *Go live*. Every registered participant without a team gets "*Hackathon is live!* Are you creating a new team or joining an existing team?" with two buttons:
- **Create new team** → team name → the team gets a join code such as `CC-482193`. The creator is the team leader.
- **Join a team** → the join code from the leader → added to that team, and the leader gets a WhatsApp message.

Team names are unique (case and spaces ignored). The team size (min / max) is set on the Go Live page. A full team can't be joined. Participants can send `my team` to see their team, `leave team` to leave it, or `cancel` to step back while creating or joining; if the leader leaves, the next member becomes leader. People who register after you go live get the buttons right after registering. *Remind* sends the message again to everyone who still has no team.

**Chat commands.** `help` lists what the bot understands. `my status` shows registration, team, problem statement and any feedback the organisers have sent. `stop updates` turns off announcements (team, question and feedback messages still arrive) and `resume updates` turns them back on.

**Problem statements and feedback.** The **Problem Statements** page sets how teams get one: *Organisers assign* (on each team card), *Leaders pick from your list*, *Teams propose their own*, or *Pick or propose*. A leader chooses right after creating the team, or later by sending `problem`. A proposal is a title and a description sent on WhatsApp. It shows under *Waiting for your approval*, where you approve it or decline it with a reason, and the team is told either way. A problem statement can have a *Max teams* limit; once full, leaders aren't offered it. *Ask leaders now* sends the choice to every leader whose team has none. Teammates are told about each choice, and anyone in the team can send `problem` to see it. Each team card shows the status (not chosen, proposed, chosen by the leader, assigned by organisers). Admins can assign or change it there, which tells the team on WhatsApp. Each team card also has feedback and a score (0–100), saved privately and sent to the team's members on WhatsApp when you tap *Send*. The CSV export includes both.

WhatsApp only delivers button messages within 24 hours of the participant's last message. For older chats, set `WHATSAPP_REENGAGEMENT_TEMPLATE_NAME` to an approved template (no variables needed). It's sent instead, and the participant's reply gets the buttons.

**Question sets and announcements.** From the **Questions** and **Announcements** pages, the admin chooses who receives a send: everyone, chosen candidates, chosen teams, people without a team, or people who haven't finished a set. Sends to many people run in the background, and a progress bar shows how many have gone out (`BROADCAST_CONCURRENCY` messages at a time). A new question never waits behind an unanswered one. A reply goes to the question it swipe-replies to, otherwise to the most recently sent open question. Scored questions keep the first answer. People outside the 24-hour window get the re-engagement template, and the message itself is delivered when they reply. Messages WhatsApp fails to deliver are re-sent when the person next messages the bot.

**How questions arrive, and formatting.** Single choice arrives as buttons (up to 3 short options) or a tap-to-open list; options too long for a list row are shown in full, numbered, in the message. Multiple answers arrive as a list: each tap adds or removes an option and *✅ Done* saves them (typing the numbers works too). Only more than 9 multiple-answer options, or a message over WhatsApp's 4096-character limit, falls back to "reply with the numbers". The editor says how each question will arrive. Text sent on WhatsApp has a formatting toolbar (bold, italic, strikethrough, monospace, lists, quote); pasting from Word or Google Docs keeps bold / italic / strikethrough, and Markdown-style `**bold**` or padded `* bold *` is fixed before sending. Headers, footers, buttons and list rows can't show formatting on WhatsApp, so markers are removed there.

**Questions, at any time.** A question (a message with `?`, or one starting with what / when / how …) is answered from the knowledge base. This works before, during and after registration. During registration, the bot then repeats the pending question. Answers come from the LLM providers in order (`anthropic` → `openai` → `groq`), or the best-matching excerpt if no LLM is available.

Every message is stored with what produced it (`template`, `team`, `broadcast`, an LLM provider or `rules`). Meta sometimes delivers the same webhook twice; duplicates are ignored by WhatsApp message ID. Use the **Test Bot** page to run the whole flow without WhatsApp. Its **New number** button lets you act as a teammate.

## Accounts, roles and the audit log
The **Dashboard** lists the next steps (proposals to review, teams without a problem statement, people without a team, missing setup), progress meters, registrations over the last 14 days and message delivery.

The owner account comes from `ADMIN_USERNAME` / `ADMIN_PASSWORD` and always has full access. Under **Settings → Accounts**, admins add an account for each organiser (*Admin*: everything) or judge (*Judge*: sees the Teams page and can write and send team feedback and scores, nothing else; the server refuses every other route). Removing an account signs it out at its next request. **Settings → Audit log** lists sign-ins (including failed ones) and every change made from the dashboard: who, what, when and from which IP. Test Bot chats and RAG playground queries aren't logged.

## Project structure
```
backend/app/
  main.py            app setup: startup checks, middleware (request id, security headers), routers
  routers/           HTTP routes per area; every admin router requires an admin token
    public.py        /health, login, /api/public/app, WhatsApp webhook
    users.py         participants, stats, shared settings, Test Bot (simulate)
    templates.py     registration templates (phase 1)
    teams.py         teams, team size, go live (phase 2)
    questions.py     question sets (polls) and responses
    knowledge.py     documents, RAG settings, playground
  inbound.py         routing of every inbound WhatsApp message (registration / teams / polls / RAG)
  registration.py    template-driven registration state machine
  teams.py           team formation: create / join with a code, leave, my team
  agent.py           RAG answers + shared text helpers (names, emails, student IDs, team names)
  rag.py             document extraction, chunking, embeddings, retrieval, answer formatting
  llm.py             Anthropic -> OpenAI -> Groq with JSON output
  whatsapp.py        Cloud API client (send, parse webhooks, signatures)
  settings_store.py  admin-editable settings (app_settings table); app_settings.py: branding / QR code
  schemas.py, db.py, config.py, auth.py
backend/tests/       pytest suite (SQLite, fake WhatsApp, no LLM calls)
frontend/src/
  ui.jsx             toasts, confirm dialogs, shared app settings, useRunner
  pages/, components/, api.js
```

## Tests and linting
```bash
docker compose run --rm --no-deps -v "$PWD/backend:/app" backend \
  sh -c "pip install -q -r requirements-dev.txt -c requirements.lock && ruff check app tests && pytest"
```

### Dependencies
`backend/requirements.txt` (and `requirements-dev.txt`) list what the app uses; `backend/requirements.lock` pins every package, direct and transitive, so each build installs exactly the same versions. After changing a requirements file, regenerate the lock in a clean Python 3.12 container and commit both:
```bash
cd backend
docker run --rm -v "$PWD:/src" python:3.12-slim sh -c   "pip install -q -r /src/requirements.txt -r /src/requirements-dev.txt && pip freeze --exclude pip --exclude setuptools --exclude wheel"   | (head -4 requirements.lock; cat) > requirements.lock.new && mv requirements.lock.new requirements.lock
```
The frontend is pinned by `frontend/package-lock.json` (`npm ci`).
The suite covers registration, questions during registration, going live, create / join / leave teams, team size limits, the webhook (verification, signatures, duplicates), authentication, rate limiting and answer formatting.

## Public demo

A read-only copy that anyone (recruiters, tech leads) can open and try without installing anything. Real WhatsApp can't be public: a Meta test number only reaches the few phones you verify. So the demo uses the dashboard's **Test Bot**, which runs the same conversation flow, and the **RAG playground**.

With `DEMO_MODE=true` the login screen shows an **Open the demo** button. The demo account can:

- open every page (participants, teams, questions, knowledge base, templates, settings) except accounts, the audit log and the participant export;
- chat with the bot in **Test Bot** and ask questions in the **Knowledge base** playground, limited per visitor (`DEMO_ACTIONS_PER_WINDOW` per `DEMO_WINDOW_MINUTES`, default 30 per 10 minutes) because each can be a paid LLM call.

It cannot change anything else (every other request returns 403), and the WhatsApp webhook is switched off unless WhatsApp credentials are set. The demo password is public by design: **never run a demo with real participant data.** Your own admin login (`ADMIN_USERNAME` / `ADMIN_PASSWORD`) stays secret and keeps full access.

The root `Dockerfile` builds the dashboard and the API into one container for hosts that run a single image (it listens on `$PORT`, default 7860, and `STATIC_DIR` makes the backend serve the dashboard):

```bash
docker build -t hackathon-agent .
docker run -p 7860:7860 --env-file deploy/demo.env.example hackathon-agent   # fill in the empty values first
```

`deploy/demo.env.example` lists the settings: `APP_ENV=production`, your owner login, a Postgres `DATABASE_URL` with the pgvector extension (use the `postgresql+psycopg://` scheme), an optional free `GROQ_API_KEY` (without a key the bot answers with the best document excerpt) and small connection pools for free-tier limits. Set them as the host's secrets, never in the repository. Free-tier limits change, so check your host's and database provider's current terms before relying on them.

## Production checklist
- Outside production, a default or too-short `JWT_SECRET` / `ADMIN_PASSWORD` (such as the ones in `.env.example`) is replaced by a random value for that run and the temporary admin password is printed in the log, so a copied `.env.example` is never exposed with a published secret. Sessions then end when the backend restarts; set real values to keep them.
- `APP_ENV=production`. The backend then **refuses to start** unless `ADMIN_PASSWORD` has 12+ characters, `JWT_SECRET` has 32+ characters (`openssl rand -hex 32`) and `WHATSAPP_APP_SECRET` is set. It also disables `/docs`.
- Change `POSTGRES_PASSWORD`, and don't publish the database port.
- Serve the dashboard over HTTPS (put a TLS proxy or load balancer in front of port 3000). Point the Meta webhook at `https://<host>/webhook`.
- Set `CORS_ORIGINS` to the dashboard's URL if the API is called from another origin.
- Back up the database on a schedule and test a restore: see [BACKUPS.md](BACKUPS.md).
- Keep `WEB_CONCURRENCY=1` (the default) unless you move document indexing to a worker: uploads are indexed in the API process, and login rate limits are per process.
- Optional: `WHATSAPP_REENGAGEMENT_TEMPLATE_NAME` so the go-live message reaches people who haven't messaged in 24 hours.

## API
Interactive docs at `http://localhost:8000/docs` (outside production). Every `/api/admin/*` route needs `Authorization: Bearer <token>` from `POST /api/auth/login`. Failed logins are rate-limited per IP (`LOGIN_MAX_ATTEMPTS` per `LOGIN_WINDOW_MINUTES`).

| Area | Routes |
|---|---|
| Public | `GET /health`, `POST /api/auth/login`, `GET /api/public/app`, `GET/POST /webhook` |
| Participants | `GET /users`, `GET /users/export`, `GET /users/{id}/messages`, `PATCH/DELETE /users/{id}`, `GET /stats` |
| Settings | `GET/PATCH /settings` (app name, WhatsApp number, QR message + backend status) |
| Test Bot | `POST /simulate` (runs the real flow, never sends WhatsApp messages) |
| Templates | `GET/POST /templates`, `PUT/DELETE /templates/{id}`, `POST /templates/{id}/activate`, `POST /templates/preview` |
| Teams | `GET/POST /teams`, `PATCH/DELETE /teams/{id}`, team members, `GET/PUT/DELETE /team/settings`, `PUT /teams/{id}/problem`, `PUT /teams/{id}/feedback`, `POST /teams/{id}/feedback/send` |
| Problem statements | `GET/POST /problem-statements`, `PATCH/DELETE /problem-statements/{id}`, `PUT /problem-statements/choice` |
| Go live | `GET/POST/DELETE /live`, `POST /live/remind`, `PUT /live/message` |
| Questions | `POST /broadcast`, question sets (`POST /question-sets/{id}/send`, `/release`, `/resend`), `GET/DELETE /responses` |
| Announcements | `GET/POST /announcements`, `POST /audience/count`, `GET /jobs`, `GET /jobs/{id}` (background send progress) |
| Knowledge base | `GET/POST /documents`, `DELETE /documents/{id}`, `GET /documents/{id}/chunks`, `POST /documents/reindex`, `GET/PUT/DELETE /rag/settings`, `POST /rag/query` |

(Admin routes are under `/api/admin`.)

## Database migrations (Alembic)
Alembic manages the schema. The backend container runs `alembic upgrade head` every time it starts, so pending migrations are applied automatically.

To change the schema:
1. Edit the models in `backend/app/db.py`.
2. Generate a migration. The stack must be running:
   ```bash
   docker compose run --rm -v "$PWD/backend:/app" backend alembic revision --autogenerate -m "add phone verified flag"
   ```
3. Review the new file in `backend/alembic/versions/`. Autogenerate can miss things like column renames, which it sees as a drop plus an add.
4. Apply it: `docker compose up -d --build backend`.

Other useful commands, each run as `docker compose run --rm backend <cmd>`:
- `alembic current`: show the database's current version
- `alembic history`: list all migrations
- `alembic downgrade -1`: roll back the last migration
- `alembic check`: fail if the models have changes with no migration yet

## Local dev without Docker
The backend needs Postgres with the pgvector extension. SQLite is not supported, because of the vector search. The simplest setup is the Docker database plus a local backend. Add a port mapping such as `"5433:5432"` to the `db` service, then:
```bash
docker compose up -d db
cd backend && python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp ../.env.example .env
echo "DATABASE_URL=postgresql+psycopg://app:app@localhost:5433/registrations" >> .env
alembic upgrade head && uvicorn app.main:app --reload

cd frontend && npm install && npm run dev                   # http://localhost:5173, proxies /api to :8000
```
