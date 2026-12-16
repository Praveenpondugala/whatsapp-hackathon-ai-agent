"""The Test Bot never touches a number that really messaged the WhatsApp bot."""

from fastapi.testclient import TestClient

from app.main import app


def text_payload(phone: str, text: str, message_id: str) -> dict:
    return {"entry": [{"changes": [{"value": {"messages": [
        {"from": phone, "id": message_id, "type": "text", "text": {"body": text}}
    ]}}]}]}


def test_test_bot_refuses_a_number_that_really_messaged_the_bot(wa, client):
    assert TestClient(app).post("/webhook", json=text_payload("910000000401", "hi", "wamid.real1")).status_code == 200
    r = client.post("/api/admin/simulate", json={"phone": "910000000401", "text": "hello"})
    assert r.status_code == 409 and "real participant" in r.json()["detail"]
    # a leading + doesn't get around it
    assert client.post("/api/admin/simulate", json={"phone": "+910000000401", "text": "hello"}).status_code == 409


def test_test_bot_still_works_for_simulated_numbers_and_follow_ups(client):
    for text in ("hi", "Asha Rao"):
        assert client.post("/api/admin/simulate", json={"phone": "910000000402", "text": text}).status_code == 200
