"""Load-related behaviour: ordered parallel webhook processing, WhatsApp retries / rate limits,
delivery reports, the 24-hour window and re-delivered poll taps."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app import whatsapp
from app.db import Message, PollAnswer, SessionLocal, User, utcnow
from app.main import app
from app.workers import KeyedQueue

# ---------- per-participant ordered queue ----------

def test_keyed_queue_keeps_order_per_participant_and_runs_participants_in_parallel():
    q = KeyedQueue(workers=8)
    seen: dict[str, list[int]] = {}
    active, peak, lock = set(), [0], threading.Lock()

    def job(key: str, n: int):
        with lock:
            assert key not in active, "two messages of one participant ran at the same time"
            active.add(key)
            peak[0] = max(peak[0], len(active))
        time.sleep(0.005)
        with lock:
            seen.setdefault(key, []).append(n)
            active.discard(key)

    for n in range(20):
        for key in ("a", "b", "c", "d"):
            q.submit(key, job, key, n)
    q.shutdown(timeout=10)
    assert all(seen[k] == list(range(20)) for k in "abcd")
    assert peak[0] > 1  # different participants were processed concurrently


def test_keyed_queue_survives_a_failing_job():
    q = KeyedQueue(workers=2)
    done = []
    q.submit("a", lambda: 1 / 0)
    q.submit("a", done.append, "next")
    q.shutdown(timeout=5)
    assert done == ["next"]


# ---------- sending: retries and rate limit ----------

class FakeResponse:
    def __init__(self, status: int, body: dict, headers: dict | None = None):
        self.status_code, self._body, self.headers = status, body, headers or {}
        self.text = str(body)

    def json(self):
        return self._body


def test_send_retries_rate_limits_then_returns_message_id(monkeypatch):
    responses = [
        FakeResponse(400, {"error": {"code": 130429, "message": "Rate limit hit"}}),
        FakeResponse(503, {"error": {"code": 131016}}),
        FakeResponse(200, {"messages": [{"id": "wamid.ok"}]}),
    ]
    sleeps = []
    monkeypatch.setattr(whatsapp._http(), "post", lambda *a, **k: responses.pop(0))
    monkeypatch.setattr(whatsapp, "_sleep", sleeps.append)
    assert whatsapp.send_text("910000000001", "hi") == "wamid.ok"
    assert len(sleeps) == 2


def test_send_does_not_retry_permanent_errors_or_read_timeouts(monkeypatch):
    calls = []

    def bad_number(*a, **k):
        calls.append(1)
        return FakeResponse(400, {"error": {"code": 131026, "message": "Message undeliverable"}})

    monkeypatch.setattr(whatsapp._http(), "post", bad_number)
    monkeypatch.setattr(whatsapp, "_sleep", lambda s: None)
    assert whatsapp.send_text("910000000001", "hi") is None and len(calls) == 1

    def read_timeout(*a, **k):
        calls.append(1)
        raise httpx.ReadTimeout("slow")  # Meta may already have it: a retry could send it twice

    monkeypatch.setattr(whatsapp._http(), "post", read_timeout)
    assert whatsapp.send_text("910000000001", "hi") is None and len(calls) == 2


def test_rate_limiter_spaces_out_sends(monkeypatch):
    waits = []
    monkeypatch.setattr(whatsapp, "_sleep", lambda s: (waits.append(s), time.sleep(s)))
    limiter = whatsapp.RateLimiter(per_second=50, burst=5)
    for _ in range(10):
        limiter.acquire()
    assert waits  # the 6th+ send had to wait for a token


# ---------- delivery reports ----------

def _status_payload(message_id: str, status: str, code: int | None = None) -> dict:
    st = {"id": message_id, "status": status, "recipient_id": "910000000201"}
    if code:
        st["errors"] = [{"code": code, "title": "Re-engagement message"}]
    return {"entry": [{"changes": [{"value": {"statuses": [st]}}]}]}


def _say_via_webhook(phone: str, text: str, message_id: str) -> None:
    payload = {"entry": [{"changes": [{"value": {"messages": [
        {"from": phone, "id": message_id, "type": "text", "text": {"body": text}}]}}]}]}
    assert TestClient(app).post("/webhook", json=payload).status_code == 200


def test_status_webhooks_track_delivery(client):
    _say_via_webhook("910000000201", "hi", "wamid.in1")
    with SessionLocal() as db:
        row = db.scalars(select(Message).where(Message.role == "assistant", Message.wa_message_id.is_not(None))).first()
        wid = row.wa_message_id
        assert row.wa_status == "accepted"
    hook = TestClient(app)
    for status in ("delivered", "sent", "read"):  # "sent" arriving late must not step back
        assert hook.post("/webhook", json=_status_payload(wid, status)).status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(Message.wa_status).where(Message.wa_message_id == wid)) == "read"
    assert client.get("/api/admin/stats").json()["delivery"].get("read") == 1


def test_failed_status_records_meta_error(wa):
    _say_via_webhook("910000000202", "hi", "wamid.in2")
    with SessionLocal() as db:
        wid = db.scalar(select(Message.wa_message_id).where(Message.wa_message_id.is_not(None)).limit(1))
    TestClient(app).post("/webhook", json=_status_payload(wid, "failed", 131047))
    with SessionLocal() as db:
        row = db.scalar(select(Message).where(Message.wa_message_id == wid))
        assert row.wa_status == "failed" and row.wa_error.startswith("131047")


# ---------- 24-hour window ----------

def test_go_live_reports_participants_outside_24h_window(client, chat):
    p = chat("910000000203")
    p.register("Asha Rao", "asha@example.com", "S2001")
    with SessionLocal() as db:
        uid = db.scalar(select(User.id).where(User.phone == p.phone))
        db.execute(update(Message).where(Message.user_id == uid).values(created_at=utcnow() - timedelta(hours=30)))
        db.commit()
    push = client.post("/api/admin/live", json={}).json()["push"]
    assert push["sent"] == 1 and push["outside_window"] == 1 and push["outside_window_names"] == ["Asha Rao"]


# ---------- poll taps ----------

def test_redelivered_poll_tap_keeps_first_answer_time(client, chat):
    p = chat("910000000204")
    p.register("Vik Das", "vik@example.com", "S2002")
    client.post("/api/admin/broadcast", json={"set_id": "s9", "questions": [
        {"id": "q1", "text": "Pick one", "options": ["A", "B"]}]})
    p.say("A", "q|s9|q1|0")
    with SessionLocal() as db:
        first = db.scalar(select(PollAnswer.answered_at))
    time.sleep(0.01)
    p.say("A", "q|s9|q1|0")  # the same tap delivered again
    with SessionLocal() as db:
        assert db.scalar(select(PollAnswer.answered_at)) == first


# ---------- edge cases ----------

def _webhook(payload) -> int:
    return TestClient(app).post("/webhook", json=payload).status_code


def _msg(phone: str, mid: str, **m) -> dict:
    return {"entry": [{"changes": [{"value": {"messages": [{"from": phone, "id": mid, **m}]}}]}]}


def test_malformed_webhook_payloads_are_acknowledged_not_retried(wa):
    for payload in ([1, 2], {"entry": None}, {"entry": [{"changes": [{"value": {"messages": [None]}}]}]}, {}):
        assert _webhook(payload) == 200
    assert wa.sent == []


def test_reactions_and_system_messages_get_no_reply(wa):
    assert _webhook(_msg("910000000301", "wamid.r1", type="reaction", reaction={"message_id": "x", "emoji": "👍"})) == 200
    assert _webhook(_msg("910000000301", "wamid.r2", type="system", system={"body": "number changed"})) == 200
    assert wa.sent == []


def test_sticker_starts_registration_then_mid_flow_asks_for_text(wa):
    _webhook(_msg("910000000302", "wamid.s1", type="sticker", sticker={"id": "1"}))
    assert "Welcome" in wa.texts_to("910000000302")[0]  # a new number: any message starts registration
    before = len(wa.texts_to("910000000302"))
    _webhook(_msg("910000000302", "wamid.s2", type="image", image={"id": "2"}))
    after = wa.texts_to("910000000302")[before:]
    assert "reply with text" in after[0] and "full name" in after[-1]  # and the question is repeated


def test_poll_tap_from_unknown_number_is_ignored(wa):
    tap = _msg("910000000303", "wamid.p0", type="interactive",
               interactive={"type": "list_reply", "list_reply": {"id": "q|s1|q1|0", "title": "A"}})
    assert _webhook(tap) == 200
    with SessionLocal() as db:
        assert db.scalar(select(User).where(User.phone == "910000000303")) is None
    assert wa.sent == []


def test_duplicate_poll_tap_delivery_is_processed_once_and_keeps_window_open(client, chat):
    p = chat("910000000304")
    p.register("Mira Sen", "mira@example.com", "S3001")
    client.post("/api/admin/broadcast", json={"set_id": "e1", "questions": [
        {"id": "q1", "text": "Pick", "options": ["A", "B"]}, {"id": "q2", "text": "Again", "options": ["C", "D"]}]})
    with SessionLocal() as db:  # their typed messages are old: only the poll tap is recent
        uid = db.scalar(select(User.id).where(User.phone == p.phone))
        db.execute(update(Message).where(Message.user_id == uid).values(created_at=utcnow() - timedelta(hours=30)))
        db.commit()
    tap = _msg(p.phone, "wamid.tap1", type="interactive",
               interactive={"type": "list_reply", "list_reply": {"id": "q|e1|q1|1", "title": "B"}})
    _webhook(tap)
    _webhook(tap)  # Meta re-delivers it
    with SessionLocal() as db:
        assert db.scalar(select(func.count(PollAnswer.id))) == 1
        assert db.scalar(select(func.count(Message.id)).where(Message.wa_message_id == "wamid.tap1")) == 1
        from app import outbound
        assert outbound.in_service_window(db, uid)


def test_messages_in_one_webhook_are_handled_in_timestamp_order(wa):
    payload = {"entry": [{"changes": [{"value": {"messages": [
        {"from": "910000000305", "id": "wamid.o2", "timestamp": "1700000002", "type": "text", "text": {"body": "Asha Rao"}},
        {"from": "910000000305", "id": "wamid.o1", "timestamp": "1700000001", "type": "text", "text": {"body": "hi"}},
    ]}}]}]}
    _webhook(payload)
    texts = wa.texts_to("910000000305")
    assert "Welcome" in texts[0] and any("email" in t.lower() for t in texts[-1:])  # "hi" first, then the name


def test_status_for_unknown_message_and_unknown_status_are_harmless(wa):
    assert _webhook(_status_payload("wamid.nope", "delivered")) == 200
    assert _webhook(_status_payload("", "failed", 131026)) == 200
    assert _webhook(_status_payload("wamid.nope2", "deleted")) == 200


def test_broadcast_to_nobody_and_go_live_with_nobody(client):
    r = client.post("/api/admin/broadcast", json={"set_id": "e2", "questions": [{"id": "q1", "text": "Pick", "options": ["A", "B"]}]})
    job = r.json()
    assert job["status"] == "done" and (job["total"], job["sent"], job["failed"], job["outside_window"]) == (0, 0, 0, 0)
    assert client.post("/api/admin/live", json={}).json()["push"]["total"] == 0


def test_repeated_broadcast_does_not_duplicate_questions(client, chat, wa):
    p = chat("910000000306")
    p.register("Om Iyer", "om@example.com", "S3002")
    body = {"set_id": "e3", "questions": [{"id": "q1", "text": "Pick", "options": ["A", "B"]}]}
    client.post("/api/admin/broadcast", json=body)
    before = len(wa.sent)
    assert client.post("/api/admin/broadcast", json=body).json()["sent"] == 1
    assert len(wa.sent) == before  # nothing re-sent: the question is already waiting


def test_send_failure_mid_broadcast_does_not_stop_others(client, chat, wa):
    a, b = chat("910000000307"), chat("910000000308")
    a.register("Ann Lee", "ann@example.com", "S3003")
    b.register("Ben Roy", "ben@example.com", "S3004")
    wa.unreachable.add(a.phone)
    r = client.post("/api/admin/broadcast", json={"set_id": "e4", "questions": [{"id": "q1", "text": "Pick", "options": ["A", "B"]}]}).json()
    assert r["sent"] == 1 and r["failed"] == 1
    wa.unreachable.clear()
    a.say("hello")  # the failed question is kept and goes out as soon as they message us
    assert "Pick" in a.text()


def test_question_dropped_outside_window_is_resent_when_they_message_again(client, chat, wa):
    p = chat("910000000309")
    p.register("Kai Bose", "kai@example.com", "S3005")
    client.post("/api/admin/broadcast", json={"set_id": "e5", "questions": [{"id": "q1", "text": "Your role?", "type": "text"}]})
    with SessionLocal() as db:
        wid = db.scalar(select(Message.wa_message_id).where(Message.provider == "broadcast"))
    _webhook(_status_payload(wid, "failed", 131047))  # Meta: dropped, their window had closed
    p.say("hello")  # they come back
    assert "Your role?" in p.text()
    with SessionLocal() as db:
        assert db.scalar(select(func.count(PollAnswer.id))) == 0  # "hello" was not taken as the answer
    p.say("Backend developer")  # now it's an answer
    with SessionLocal() as db:
        assert db.scalar(select(PollAnswer.answer)) == "Backend developer"


# ---------- reply latency ----------

def test_broadcasts_are_low_priority_and_replies_are_not(client, chat, wa):
    p = chat("910000000310")
    p.register("Ira Nair", "ira@example.com", "S3006")
    client.post("/api/admin/live", json={})
    client.post("/api/admin/broadcast", json={"set_id": "e6", "questions": [{"id": "q1", "text": "Pick", "options": ["A", "B"]}]})
    assert wa.bulk == [True, True]  # go-live push + first question
    _webhook(_msg(p.phone, "wamid.l1", type="text", text={"body": "my team"}))
    assert wa.bulk[-1] is False  # a reply to someone chatting jumps the broadcast queue


def test_broadcast_limiter_caps_bulk_rate_below_total(monkeypatch):
    from app.config import get_settings

    s = get_settings()
    monkeypatch.setattr(whatsapp, "_bulk_limiter", None)
    assert whatsapp._broadcast_limiter().rate == s.whatsapp_max_per_second * s.whatsapp_broadcast_share
    assert whatsapp._broadcast_limiter().rate < whatsapp._rate_limiter().rate


def test_question_shows_typing_indicator_but_other_messages_do_not(wa, monkeypatch):
    shown = []
    monkeypatch.setattr(whatsapp, "show_typing", shown.append)
    _webhook(_msg("910000000311", "wamid.t1", type="text", text={"body": "hi"}))
    _webhook(_msg("910000000311", "wamid.t2", type="text", text={"body": "When does the hackathon start?"}))
    assert shown == ["wamid.t2"]


def test_queue_reports_wait_and_processing_times():
    q = KeyedQueue(workers=2)
    for i in range(5):
        q.submit(str(i), time.sleep, 0.01)
    q.shutdown(timeout=5)
    st = q.stats()
    assert st["queued"] == 0 and st["processing_p95_seconds"] >= 0.01 and "wait_p95_seconds" in st


def test_join_sees_a_lock_committed_while_its_session_had_the_team_cached(client, chat):
    lead = chat("910000000312")
    lead.register("Ravi Menon", "ravi@example.com", "S3007")
    joiner = chat("910000000313")
    joiner.register("Sana Ali", "sana@example.com", "S3008")
    client.post("/api/admin/live", json={})
    lead.say("Create new team", "team|create")
    lead.say("Night Owls")
    from app import teams as teams_mod
    from app.db import Team

    with SessionLocal() as db:
        team = db.scalar(select(Team))
        assert team.locked is False  # this session now has the team cached (identity map)
        client.put(f"/api/admin/teams/{team.id}/lock", json={"locked": True})  # admin locks it meanwhile
        user = db.scalar(select(User).where(User.phone == joiner.phone))
        joined, error = teams_mod.join(db, user, team.join_code)
        assert joined is None and "locked" in error


def test_lock_all_set_by_admin_is_seen_by_a_session_that_read_it_before(client):
    from app import teams as teams_mod

    with SessionLocal() as db:
        assert teams_mod.all_locked(db) is False  # cached in this session
        client.put("/api/admin/teams/lock", json={"locked": True})
        assert teams_mod.all_locked(db) is True


def test_concurrent_question_embeddings_are_batched_one_run_at_a_time(monkeypatch):
    from app import rag as rag_mod

    runs, active, peak = [], [0], [0]
    guard = threading.Lock()

    def fake_embed(texts):
        with guard:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with guard:
            active[0] -= 1
            runs.append(len(texts))
        return [[float(len(t))] for t in texts]

    monkeypatch.setattr(rag_mod, "embed", fake_embed)
    questions = [f"q{'x' * i}" for i in range(40)]
    with ThreadPoolExecutor(40) as ex:
        vecs = list(ex.map(rag_mod.embed_query, questions))
    assert vecs == [[float(len(q))] for q in questions]  # each caller got its own vector
    assert peak[0] == 1  # never two embedding runs at once (CPU / memory)
    assert len(runs) < 10 and sum(runs) == 40  # batched, not 40 separate runs


def test_embedding_error_reaches_every_waiting_question(monkeypatch):
    from app import rag as rag_mod

    monkeypatch.setattr(rag_mod, "embed", lambda texts: (_ for _ in ()).throw(RuntimeError("model missing")))
    with ThreadPoolExecutor(5) as ex:
        futures = [ex.submit(rag_mod.embed_query, "q") for _ in range(5)]
    assert all(isinstance(f.exception(), RuntimeError) for f in futures)
