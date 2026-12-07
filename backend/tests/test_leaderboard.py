"""Leaderboard: how many people picked each option of a question with options."""

POLL = {"id": "p1", "type": "poll", "text": "Pick a colour", "options": ["Red", "Blue", "Green"], "correct": ["Blue"]}
MULTI = {"id": "m1", "type": "multi", "text": "Which stacks?", "options": ["Python", "Go", "React"],
         "correct": ["Python", "React"]}
TEXT = {"id": "t1", "type": "text", "text": "Why?"}


def test_leaderboard_counts_each_option(client, chat):
    r = client.post("/api/admin/question-sets", json={"title": "Quiz", "questions": [POLL, MULTI, TEXT]})
    assert r.status_code == 201, r.text
    people = [chat(f"9198765430{i}") for i in range(3)]
    for i, p in enumerate(people):
        p.register(f"Person {'ABC'[i]}", f"p{i}@example.com", f"S{i}")
    client.post(f"/api/admin/question-sets/{r.json()['id']}/send")
    for p, opt, multi in zip(people, [1, 1, 0], ["1, 3", "1", "2 3"], strict=True):
        p.say(POLL["options"][opt], f"q|{r.json()['id']}|p1|{opt}")
        p.say(multi)

    qs = {q["question_id"]: q for q in client.get("/api/admin/leaderboard").json()["questions"]}
    assert qs["p1"]["options"] == [
        {"option": "Red", "count": 1, "correct": False},
        {"option": "Blue", "count": 2, "correct": True},
        {"option": "Green", "count": 0, "correct": False},
    ]
    # each picked option of a multiple-answer reply counts once
    assert [(o["option"], o["count"], o["correct"]) for o in qs["m1"]["options"]] == [
        ("Python", 2, True), ("Go", 1, False), ("React", 2, True),
    ]
    assert qs["p1"]["other"] == qs["m1"]["other"] == 0
    assert "options" not in qs["t1"]  # typed-answer questions have no options
