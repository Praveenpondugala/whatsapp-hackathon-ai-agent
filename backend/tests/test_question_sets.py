"""Question set library (drafts, sent, duplicate, delete), multiple-answer questions and admin-entered answers."""

import pytest

from app import answers as ans

MULTI = {"id": "m1", "type": "multi", "text": "Which stacks do you use?", "options": ["Python", "Go", "React", "Rust"],
         "correct": ["Python", "React"]}
POLL = {"id": "p1", "type": "poll", "text": "Team size?", "options": ["3", "4", "5"], "correct": ["4"]}
TEXT = {"id": "t1", "type": "text", "text": "Your role?"}


def draft(client, questions=None, title="Day 1 quiz"):
    r = client.post("/api/admin/question-sets", json={"title": title, "questions": questions or [POLL, MULTI]})
    assert r.status_code == 201, r.text
    return r.json()


# ---------- parsing and scoring ----------

@pytest.mark.parametrize("reply, expected", [
    ("1, 3", ["Python", "React"]),
    ("3,1", ["Python", "React"]),
    ("1 3", ["Python", "React"]),
    ("1 and 3", ["Python", "React"]),
    ("1;3;3", ["Python", "React"]),
    ("2.", ["Go"]),
    ("python, react", ["Python", "React"]),
    ("Rust", ["Rust"]),
])
def test_parse_multi_accepts_numbers_and_option_text(reply, expected):
    assert ans.parse_multi(reply, MULTI["options"]) == expected


@pytest.mark.parametrize("reply", ["", "5", "0", "1, 9", "hello", "1, java"])
def test_parse_multi_rejects_anything_invalid(reply):
    assert ans.parse_multi(reply, MULTI["options"]) is None


def test_option_containing_a_comma_can_be_picked_by_its_text():
    assert ans.parse_multi("Yes, definitely", ["Yes, definitely", "No"]) == ["Yes, definitely"]


def test_multi_scoring_needs_exactly_the_right_options():
    assert ans.is_correct(MULTI, "Python, React") is True
    assert ans.is_correct(MULTI, "Python") is False  # missing one
    assert ans.is_correct(MULTI, "Python, Go, React") is False  # one too many
    assert ans.is_correct({**MULTI, "correct": []}, "Python") is None  # not scored


# ---------- library lifecycle ----------

def test_draft_is_saved_on_the_server_and_editable(client):
    s = draft(client)
    assert s["status"] == "draft" and s["sent_at"] is None
    listed = client.get("/api/admin/question-sets").json()
    assert [x["id"] for x in listed] == [s["id"]]
    r = client.put(f"/api/admin/question-sets/{s['id']}", json={"title": "Renamed", "questions": [TEXT]})
    assert r.status_code == 200 and r.json()["title"] == "Renamed" and r.json()["questions"][0]["type"] == "text"


def test_create_is_idempotent_for_the_same_draft_id(client):
    body = {"id": "abc123", "title": "A", "questions": [TEXT]}
    assert client.post("/api/admin/question-sets", json=body).status_code == 201
    assert client.post("/api/admin/question-sets", json={**body, "title": "B"}).status_code == 201
    assert [s["title"] for s in client.get("/api/admin/question-sets").json()] == ["B"]


@pytest.mark.parametrize("question, message", [
    ({**POLL, "options": ["3"]}, "at least 2 options"),
    ({**POLL, "options": ["A", "a"]}, "duplicate options"),
    ({**POLL, "correct": ["9"]}, "must be one of its options"),
    ({**POLL, "correct": ["3", "4"]}, "only one correct"),
    ({**MULTI, "text": "  "}, "is empty"),
])
def test_invalid_questions_are_rejected(client, question, message):
    r = client.post("/api/admin/question-sets", json={"questions": [question]})
    assert r.status_code == 400 and message in r.json()["detail"]


def test_sent_set_is_locked_and_can_be_reused_by_duplicating(client, chat):
    chat("910000000501").register("Asha Rao", "asha@example.com", "S5001")
    s = draft(client)
    r = client.post(f"/api/admin/question-sets/{s['id']}/send")
    assert r.status_code == 200 and r.json()["sent"] == 1 and r.json()["set"]["status"] == "sent"

    assert client.put(f"/api/admin/question-sets/{s['id']}", json={"questions": [TEXT]}).status_code == 409
    assert client.post(f"/api/admin/question-sets/{s['id']}/send").status_code == 409

    copy = client.post(f"/api/admin/question-sets/{s['id']}/duplicate").json()
    assert copy["status"] == "draft" and copy["title"] == "Day 1 quiz (copy)" and copy["copied_from"] == s["id"]
    assert [q["text"] for q in copy["questions"]] == [q["text"] for q in s["questions"]]
    assert {q["id"] for q in copy["questions"]}.isdisjoint({q["id"] for q in s["questions"]})  # separate answers


def test_second_round_keeps_answers_separate(client, chat):
    p = chat("910000000502")
    p.register("Ravi Kumar", "ravi@example.com", "S5002")
    first = draft(client, [POLL])
    client.post(f"/api/admin/question-sets/{first['id']}/send")
    p.say("4", f"q|{first['id']}|p1|1")
    second = client.post(f"/api/admin/question-sets/{first['id']}/duplicate").json()
    client.post(f"/api/admin/question-sets/{second['id']}/send")
    qid = second["questions"][0]["id"]
    p.say("3", f"q|{second['id']}|{qid}|0")
    answers = {a["set_id"]: a["answer"] for a in client.get("/api/admin/responses").json()}
    assert answers == {first["id"]: "4", second["id"]: "3"}
    sets = {x["id"]: x for x in client.get("/api/admin/question-sets").json()}
    assert sets[first["id"]]["respondents"] == 1 and sets[second["id"]]["respondents"] == 1


def test_sending_never_reasks_an_answered_question(client, chat, wa):
    p = chat("910000000503")
    p.register("Neha Jain", "neha@example.com", "S5003")
    body = {"set_id": "legacy1", "questions": [POLL]}
    client.post("/api/admin/broadcast", json=body)
    p.say("4", "q|legacy1|p1|1")
    before = len(wa.sent)
    client.post("/api/admin/broadcast", json=body)  # legacy endpoint: same set again
    assert len(wa.sent) == before


def test_deleting_a_set_removes_its_waiting_questions(client, chat):
    p = chat("910000000504")
    p.register("Kiran Das", "kiran@example.com", "S5004")
    s = draft(client, [TEXT])
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    assert client.delete(f"/api/admin/question-sets/{s['id']}").status_code == 204
    p.say("I build the backend")  # no longer an answer to anything
    assert client.get("/api/admin/responses").json() == []
    assert client.get("/api/admin/question-sets").json() == []


# ---------- multiple answers on WhatsApp ----------

def _rows(msg):
    return msg["interactive"]["action"]["sections"][0]["rows"]


def test_multi_question_is_sent_as_a_list_with_done(client, chat, wa):
    chat("910000000505").register("Meera Nair", "meera@example.com", "S5005")
    s = draft(client, [MULTI])
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    _, msg = [m for m in wa.sent if m[0] == "910000000505"][-1]
    assert msg["interactive"]["type"] == "list"
    assert [r["title"] for r in _rows(msg)] == ["Python", "Go", "React", "Rust", "✅ Done"]
    body = msg["interactive"]["body"]["text"]
    assert "Select all that apply" in body and "Which stacks do you use?" in body and "*✅ Done*" in body
    assert msg["interactive"]["header"]["text"] == "Day 1 quiz"


def test_multi_taps_toggle_options_and_done_saves(client, chat):
    p = chat("910000000525")
    p.register("Isha Rao", "isha@example.com", "S5025")
    s = draft(client, [MULTI, POLL])
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    qid = f"q|{s['id']}|m1"
    p.say("✅ Done", f"{qid}|done")
    assert "Nothing picked yet" in p.text()
    p.say("React", f"{qid}|2")
    p.say("Go", f"{qid}|1")
    p.say("Go", f"{qid}|1")  # a second tap removes it again
    p.say("Python", f"{qid}|0")
    assert "Picked so far:* Python, React" in p.text()
    assert client.get("/api/admin/responses").json() == []  # nothing saved before Done
    p.say("✅ Done", f"{qid}|done")
    assert "Answer saved:* Python, React" in p.text() and any("Team size?" in m["text"] for m in p.mine())
    [a] = client.get("/api/admin/responses").json()
    assert a["answer"] == "Python, React"
    p.say("Go", f"{qid}|1")
    assert "already answered" in p.text()


def test_multi_reply_is_stored_confirmed_and_scored(client, chat):
    p = chat("910000000506")
    p.register("Tara Bhat", "tara@example.com", "S5006")
    s = draft(client, [MULTI, POLL])
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    p.say("3, 1")
    assert "Answer saved:* Python, React" in p.text()
    assert any("Team size?" in m["text"] for m in p.mine())  # the next question follows
    [a] = client.get("/api/admin/responses").json()
    assert a["answer"] == "Python, React" and a["question_type"] == "multi" and a["source"] == "whatsapp"
    board = client.get("/api/admin/leaderboard").json()
    assert board["rows"][0]["correct"] == 1
    assert next(q for q in board["questions"] if q["question_id"] == "m1")["correct"] == 1


def test_invalid_multi_reply_asks_again_and_saves_nothing(client, chat):
    p = chat("910000000507")
    p.register("Om Iyer", "om@example.com", "S5007")
    s = draft(client, [MULTI])
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    p.say("7")
    assert "isn't a valid choice" in p.text() and "from 1 to 4" in p.text()
    assert client.get("/api/admin/responses").json() == []
    p.say("2")
    assert client.get("/api/admin/responses").json()[0]["answer"] == "Go"


def test_question_about_the_event_is_answered_while_multi_is_open(client, chat):
    p = chat("910000000508")
    p.register("Ann Lee", "ann@example.com", "S5008")
    s = draft(client, [MULTI])
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    p.say("When does the hackathon start?")
    assert "10 Dec" in p.text()  # answered from the knowledge base, not treated as a bad choice
    p.say("1")
    assert client.get("/api/admin/responses").json()[0]["answer"] == "Python"


# ---------- answers entered by an admin ----------

def test_admin_can_record_answers_for_a_participant(client, chat):
    p = chat("910000000509")
    p.register("Zara Khan", "zara@example.com", "S5009")
    uid = p.client.get("/api/admin/users").json()["items"][0]["id"]
    s = draft(client, [MULTI, POLL, TEXT])
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    r = client.post(f"/api/admin/question-sets/{s['id']}/responses",
                    json={"user_id": uid, "answers": {"m1": ["React", "Python"], "p1": "4", "t1": "Designer"}})
    assert r.status_code == 201 and r.json()["saved"] == 3
    got = {a["question_id"]: (a["answer"], a["source"]) for a in client.get("/api/admin/responses").json()}
    assert got == {"m1": ("Python, React", "admin"), "p1": ("4", "admin"), "t1": ("Designer", "admin")}
    p.say("I'm a developer")  # those questions are no longer waiting on WhatsApp: not taken as an answer
    assert {a["answer"] for a in client.get("/api/admin/responses").json() if a["question_id"] == "t1"} == {"Designer"}


def test_admin_answers_are_validated(client, chat):
    p = chat("910000000510")
    p.register("Dev Shah", "dev@example.com", "S5010")
    uid = client.get("/api/admin/users").json()["items"][0]["id"]
    s = draft(client, [POLL])
    assert client.post(f"/api/admin/question-sets/{s['id']}/responses", json={"user_id": uid, "answers": {"p1": "4"}}).status_code == 409
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    bad = client.post(f"/api/admin/question-sets/{s['id']}/responses", json={"user_id": uid, "answers": {"p1": "7"}})
    assert bad.status_code == 400
    missing = client.post(f"/api/admin/question-sets/{s['id']}/responses", json={"user_id": 9999, "answers": {"p1": "4"}})
    assert missing.status_code == 404


def test_admin_answer_for_the_question_on_screen_sends_the_next_one(client, chat, wa):
    p = chat("910000000511")
    p.register("Isha Roy", "isha@example.com", "S5011")
    uid = client.get("/api/admin/users").json()["items"][0]["id"]
    s = draft(client, [TEXT, MULTI])
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    assert "Your role?" in wa.texts_to("910000000511")[-1]
    client.post(f"/api/admin/question-sets/{s['id']}/responses", json={"user_id": uid, "answers": {"t1": "Designer"}})
    assert "Which stacks do you use?" in wa.texts_to("910000000511")[-1]  # the next question is on their screen now
    p.say("1, 2")  # so this answers it, not the question the admin already filled in
    got = {a["question_id"]: a["answer"] for a in client.get("/api/admin/responses").json()}
    assert got == {"t1": "Designer", "m1": "Python, Go"}


def test_deleting_the_set_on_screen_sends_the_next_waiting_question(client, chat, wa):
    p = chat("910000000512")
    p.register("Yash Pal", "yash@example.com", "S5012")
    first = draft(client, [TEXT], title="First")
    second = draft(client, [{**TEXT, "id": "t2", "text": "Your college?"}], title="Second")
    client.post(f"/api/admin/question-sets/{first['id']}/send")
    client.post(f"/api/admin/question-sets/{second['id']}/send")
    client.delete(f"/api/admin/question-sets/{first['id']}")
    assert "Your college?" in wa.texts_to("910000000512")[-1]
    p.say("IIT Madras")
    [a] = client.get("/api/admin/responses").json()
    assert (a["set_id"], a["answer"]) == (second["id"], "IIT Madras")


# ---------- releasing questions one at a time (manual pacing) ----------

def test_manual_set_sends_only_the_first_question_then_waits_for_the_admin(client, chat, wa):
    p = chat("910000000513")
    p.register("Riya Sen", "riya@example.com", "S5013")
    s = draft(client, [TEXT, POLL, MULTI])
    client.put(f"/api/admin/question-sets/{s['id']}", json={"title": s["title"], "questions": [TEXT, POLL, MULTI], "pacing": "manual"})
    r = client.post(f"/api/admin/question-sets/{s['id']}/send").json()
    assert r["set"]["pacing"] == "manual" and r["set"]["released"] == 1
    assert "Your role?" in wa.texts_to("910000000513")[-1]
    before = len(wa.sent)
    p.say("Designer")  # answering Q1 does not bring Q2: the admin hasn't released it
    assert "Team size?" not in p.text()  # answering Q1 does not bring Q2: not released yet

    r = client.post(f"/api/admin/question-sets/{s['id']}/release")
    assert r.status_code == 200 and r.json()["question"]["id"] == "p1" and r.json()["set"]["released"] == 2
    assert len(wa.sent) == before + 1  # Q2 went out now

    board = client.get("/api/admin/leaderboard").json()  # Q3 isn't out yet: not on the leaderboard
    assert [q["question_id"] for q in board["questions"]] == ["t1", "p1"]


def test_released_question_goes_out_even_if_an_earlier_one_is_unanswered(client, chat, wa):
    p = chat("910000000514")
    p.register("Aman Gill", "aman@example.com", "S5014")
    s = draft(client, [TEXT, POLL])
    client.put(f"/api/admin/question-sets/{s['id']}", json={"questions": [TEXT, POLL], "pacing": "manual"})
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    client.post(f"/api/admin/question-sets/{s['id']}/release")
    assert "Team size?" in wa.texts_to(p.phone)[-1]  # Q2 is sent although Q1 is still open
    p.say("4", f"q|{s['id']}|p1|1")  # Q2 tapped
    p.say("Backend dev")  # a typed reply goes to the open typed question (Q1)
    got = {a["question_id"]: a["answer"] for a in client.get("/api/admin/responses").json()}
    assert got == {"p1": "4", "t1": "Backend dev"}
    assert client.post(f"/api/admin/question-sets/{s['id']}/release").status_code == 409  # all released


def test_new_set_is_not_blocked_by_an_unanswered_earlier_set(client, chat, wa):
    p = chat("910000000520")
    p.register("Lata Iyer", "lata@example.com", "S5020")
    first = draft(client, [TEXT], title="First")
    second = draft(client, [POLL], title="Second")
    client.post(f"/api/admin/question-sets/{first['id']}/send")
    client.post(f"/api/admin/question-sets/{second['id']}/send")
    assert "Team size?" in wa.texts_to(p.phone)[-1]


def test_typed_reply_goes_to_the_question_it_swipe_replies_to(client, chat, wa):
    from sqlalchemy import select

    from app import inbound, whatsapp
    from app.db import Message, SessionLocal

    p = chat("910000000521")
    p.register("Meera Das", "meera@example.com", "S5021")
    first = draft(client, [TEXT], title="First")
    second = draft(client, [{**TEXT, "id": "t2", "text": "Your college?"}], title="Second")
    client.post(f"/api/admin/question-sets/{first['id']}/send")
    client.post(f"/api/admin/question-sets/{second['id']}/send")
    with SessionLocal() as db:  # the participant swipes to reply to the first question (not the latest)
        wid = db.scalar(select(Message.wa_message_id).where(Message.ref == f"q|{first['id']}|t1"))
        inbound.handle(db, whatsapp.Inbound(phone=p.phone, message_id="wamid.ctx1", text="Designer", context_id=wid),
                       inbound.Outbox(send=False))
    [a] = client.get("/api/admin/responses").json()
    assert (a["set_id"], a["answer"]) == (first["id"], "Designer")


def test_small_talk_and_questions_are_not_saved_as_typed_answers(client, chat):
    p = chat("910000000522")
    p.register("Ravi Teja", "raviteja@example.com", "S5022")
    s = draft(client, [TEXT])
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    p.say("thanks")
    p.say("When does it start?")
    assert client.get("/api/admin/responses").json() == []
    p.say("Designer")
    assert [a["answer"] for a in client.get("/api/admin/responses").json()] == ["Designer"]


def test_single_choice_can_be_answered_by_typing(client, chat):
    p = chat("910000000523")
    p.register("Gita Rao", "gita@example.com", "S5023")
    s = draft(client, [POLL])
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    p.say("2")
    assert [a["answer"] for a in client.get("/api/admin/responses").json()] == ["4"]


def test_scored_question_keeps_the_first_answer(client, chat):
    p = chat("910000000524")
    p.register("Hari Nair", "hari@example.com", "S5024")
    s = draft(client, [POLL])
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    p.say("3", f"q|{s['id']}|p1|0")
    p.say("4", f"q|{s['id']}|p1|1")  # tapping the right answer after the reveal changes nothing
    assert [a["answer"] for a in client.get("/api/admin/responses").json()] == ["3"]


def test_question_answer_while_mid_team_step_is_not_taken_as_team_choice(client, chat):
    p = chat("910000000525")
    p.register("Joy Sen", "joy@example.com", "S5025")
    client.post("/api/admin/live", json={})
    p.say("Join a team", "team|join")  # starts the join step, never finishes
    s = draft(client, [POLL])
    client.post(f"/api/admin/question-sets/{s['id']}/send")  # asked after the team prompt
    p.say("1")
    assert [a["answer"] for a in client.get("/api/admin/responses").json()] == ["3"]
    p.say("cancel")
    assert any(b["title"] == "Create new team" for m in p.mine() for b in m["buttons"])


def test_release_needs_a_sent_manual_set_and_duplicates_keep_pacing(client, chat):
    chat("910000000515").register("Nina Paul", "nina@example.com", "S5015")
    auto = draft(client, [TEXT, POLL])
    assert client.post(f"/api/admin/question-sets/{auto['id']}/release").status_code == 409  # draft
    client.post(f"/api/admin/question-sets/{auto['id']}/send")
    assert client.post(f"/api/admin/question-sets/{auto['id']}/release").status_code == 409  # auto set
    assert client.get(f"/api/admin/question-sets/{auto['id']}").json()["released"] == 2
    manual = client.post("/api/admin/question-sets", json={"questions": [TEXT], "pacing": "manual"}).json()
    copy = client.post(f"/api/admin/question-sets/{manual['id']}/duplicate").json()
    assert copy["pacing"] == "manual" and copy["released"] == 0


# ---------- how questions look on WhatsApp ----------

def test_single_choice_has_title_header_progress_and_footer(client, chat, wa):
    chat("910000000516").register("Lia Das", "lia@example.com", "S5016")
    s = draft(client, [POLL, TEXT])
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    _, msg = [m for m in wa.sent if m[0] == "910000000516"][-1]
    i = msg["interactive"]
    assert i["header"]["text"] == "Day 1 quiz"
    assert i["body"]["text"] == "_Question 1 of 2_\n\nTeam size?"
    assert "Tap one of the buttons" in i["footer"]["text"]


def test_long_options_use_a_list_with_the_full_text_as_description(client, chat, wa):
    chat("910000000517").register("Raj Iyer", "raj@example.com", "S5017")
    long = "Only open-source libraries and frameworks"
    s = draft(client, [{**POLL, "options": ["Yes", long], "correct": []}])
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    _, msg = [m for m in wa.sent if m[0] == "910000000517"][-1]
    rows = msg["interactive"]["action"]["sections"][0]["rows"]
    assert msg["interactive"]["type"] == "list"
    assert len(rows[1]["title"]) <= 24 and rows[1]["description"] == long


def test_options_over_the_limit_are_rejected(client):
    r = client.post("/api/admin/question-sets", json={"questions": [{**POLL, "options": ["A", "x" * 201], "correct": []}]})
    assert r.status_code == 400 and "200 characters" in r.json()["detail"]


def test_single_choice_too_long_for_a_row_is_a_list_with_numbered_options(client, chat, wa):
    p = chat("910000000520")
    p.register("Ved Shah", "ved@example.com", "S5020")
    long = "Yes, as long as it is open source and you list it in your submission's README"  # > 72
    s = draft(client, [{**POLL, "options": ["No", long], "correct": [long]}, TEXT])
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    _, msg = [m for m in wa.sent if m[0] == "910000000520"][-1]
    assert msg["interactive"]["type"] == "list"
    assert f"2️⃣  {long}" in msg["interactive"]["body"]["text"]  # shown in full in the body
    assert [r["title"][:3] for r in _rows(msg)] == ["1. ", "2. "]
    p.say("1, 2")  # typing still works, one choice only
    assert "*one* option, from 1 to 2" in p.text()
    row = _rows(msg)[1]
    p.say(row["title"], row["id"])
    assert "Your role?" in p.text()  # the next question follows
    [a] = client.get("/api/admin/responses").json()
    assert a["answer"] == long and ans.is_correct(s["questions"][0], a["answer"]) is True


def test_long_single_choice_question_is_still_a_tappable_list(client, chat, wa):
    chat("910000000521").register("Zoe Paul", "zoe@example.com", "S5021")
    s = draft(client, [{**POLL, "text": "Rules: " + "x" * 2000}])  # too long for a button message
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    _, msg = [m for m in wa.sent if m[0] == "910000000521"][-1]
    assert msg["interactive"]["type"] == "list" and "x" * 2000 in msg["interactive"]["body"]["text"]


def test_formatting_is_fixed_for_whatsapp():
    from app import formatting, whatsapp

    assert formatting.normalize("**Bold** and * padded * and ~~old~~") == "*Bold* and *padded* and ~old~"
    assert formatting.normalize("5 * 3 * 2 and `a ** b`") == "5 * 3 * 2 and `a ** b`"
    payload = whatsapp._interactive({"type": "buttons", "header": "*Quiz*", "text": "**Pick** one",
                                     "buttons": [{"id": "q|1", "title": "_Yes_"}]})
    assert payload["header"]["text"] == "Quiz" and payload["body"]["text"] == "*Pick* one"
    assert payload["action"]["buttons"][0]["reply"]["title"] == "Yes"


def test_last_answer_gets_a_thank_you(client, chat):
    p = chat("910000000518")
    p.register("Sam Roy", "sam@example.com", "S5018")
    s = draft(client, [TEXT])
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    p.say("Designer")
    assert "All done!" in p.text() and "*Day 1 quiz*" in p.text()


def test_manual_set_says_the_next_question_is_coming(client, chat):
    p = chat("910000000519")
    p.register("Uma Rao", "uma@example.com", "S5019")
    s = client.post("/api/admin/question-sets", json={"title": "Live", "questions": [TEXT, POLL], "pacing": "manual"}).json()
    client.post(f"/api/admin/question-sets/{s['id']}/send")
    p.say("Designer")
    assert "next question will be sent to you shortly" in p.text() and "All done" not in p.text()
