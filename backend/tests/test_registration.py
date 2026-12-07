"""Phase 1: individual registration through the active template, with knowledge-base answers at any point."""


def test_full_registration(chat):
    a = chat("910000000001")
    a.say("Register for this hackathon")
    assert "Welcome" in a.text() and "full name" in a.text()
    a.say("Priya Shah")
    assert "email" in a.text().lower()
    a.say("priya@example.com")
    assert "student ID" in a.text()
    a.say("S1023")
    assert "Priya Shah" in a.text() and "S1023" in a.text()
    a.tap("Confirm")
    assert "Thanks for registering" in a.text()


def test_question_during_registration_is_answered_then_question_repeated(chat):
    a = chat("910000000002")
    a.say("hi")
    a.say("when does the hackathon start?")
    texts = [m["text"] for m in a.mine()]
    assert "10 Dec" in texts[0]
    assert texts[-1] == "What's your full name?"
    assert a.mine()[0]["provider"] == "rules"


def test_invalid_email_is_rejected(chat):
    a = chat("910000000003")
    a.say("hi")
    a.say("Priya Shah")
    a.say("not-an-email")
    assert "email" in a.text().lower()
    a.say("priya@example.com")
    assert "student ID" in a.text()


def test_duplicate_email_and_student_id_are_rejected(chat):
    chat("910000000004").register("Priya Shah", "priya@example.com", "S1023")
    b = chat("910000000005")
    b.say("hi")
    b.say("Rahul Kumar")
    b.say("priya@example.com")
    assert "already" in b.text().lower()


def test_registered_user_saying_hi_is_told_they_are_registered(chat):
    a = chat("910000000006")
    a.register("Priya Shah", "priya@example.com", "S1023")
    a.say("hi")
    assert "already registered" in a.text()


def test_registered_user_question_is_answered_from_knowledge_base(chat):
    a = chat("910000000007")
    a.register("Priya Shah", "priya@example.com", "S1023")
    a.say("when does it start?")
    reply = a.mine()[0]
    assert reply["sources"] == ["faq.pdf"]
    assert "*help@hack.org*" in reply["text"]  # emails are highlighted


def test_unknown_question_gets_polite_fallback(chat):
    a = chat("910000000008")
    a.register("Priya Shah", "priya@example.com", "S1023")
    a.say("is there parking?")
    assert "don't have an answer" in a.text()


def test_llm_answer_is_used_and_trimmed(chat, monkeypatch, client):
    from app import llm
    from app.llm import LLMResult

    long_reply = "Lunch is provided. " * 40
    monkeypatch.setattr(llm, "chat_json", lambda m: LLMResult(data={"reply": long_reply, "sources": []}, provider="groq"))
    client.put("/api/admin/rag/settings", json={**client.get("/api/admin/rag/settings").json()["values"], "answer_max_chars": 100})
    a = chat("910000000009")
    a.register("Priya Shah", "priya@example.com", "S1023")
    a.say("is lunch provided?")
    reply = a.mine()[0]
    assert reply["provider"] == "groq"
    assert len(reply["text"]) <= 100
