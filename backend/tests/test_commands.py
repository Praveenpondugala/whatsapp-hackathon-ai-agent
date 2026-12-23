"""help / my status / stop updates."""

from test_announcements import announce

PHONE = "910000000801"


def test_help_during_registration_repeats_the_question(chat):
    p = chat(PHONE)
    first = p.say("hi")
    replies = p.say("help")
    assert "What you can send me" in replies[0]["text"]
    assert len(replies) > 1 and first  # the pending question follows


def test_status_shows_registration_and_team(chat):
    p = chat(PHONE)
    p.register("Asha Rao", "asha@example.com", "S8001")
    text = p.say("My status")[0]["text"]
    assert "Asha Rao" in text and "Team: none yet" in text and "Announcements: on" in text


def test_stop_updates_skips_announcements_until_resumed(client, chat, wa):
    a, b = chat(PHONE), chat("910000000802")
    a.register("Asha Rao", "asha@example.com", "S8001")
    b.register("Bala Das", "bala@example.com", "S8002")
    a.say("stop updates")

    count = client.post("/api/admin/audience/count", json={"kind": "all"}).json()
    assert count["count"] == 2 and count["opted_out"] == 1
    assert announce(client, "Lunch in Hall B")["total"] == 1
    assert not any("Hall B" in t for t in wa.texts_to(a.phone))

    a.say("resume updates")
    assert announce(client, "Dinner in Hall C")["total"] == 2
