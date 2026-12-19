"""Registered Candidates and Teams downloads as CSV, Excel and PDF."""

import io

import pytest
from openpyxl import load_workbook

from tests.test_roles import JUDGE_PW, add_judge, sign_in


@pytest.fixture
def people(client, chat):
    a = chat("910000000401")
    a.register("Priya Shah", "priya@example.com", "S1023")
    b = chat("910000000402")
    b.register("Ravi Kumar", "ravi@example.com", "S2045")
    team = client.post("/api/admin/teams", json={"name": "Code Crushers"}).json()
    client.post(f"/api/admin/teams/{team['id']}/members", json={"name": "Anu Rao", "email": "anu@example.com"})
    client.post("/api/admin/teams", json={"name": "Empty Team"})
    return client


def sheet(resp):
    ws = load_workbook(io.BytesIO(resp.content)).active
    return [[c.value for c in row] for row in ws.iter_rows()]


def test_candidates_excel_has_every_matching_row_and_filters(people):
    r = people.get("/api/admin/users/export", params={"format": "xlsx"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert 'filename="candidates-' in r.headers["content-disposition"] and ".xlsx" in r.headers["content-disposition"]
    rows = sheet(r)
    assert rows[0][:6] == ["Name", "Phone No", "Email", "Student ID", "Team", "Role"] and rows[0][-1] == "Registered"
    assert {row[0] for row in rows[1:]} == {"Priya Shah", "Ravi Kumar"}

    rows = sheet(people.get("/api/admin/users/export", params={"format": "xlsx", "search": "ravi"}))
    assert [row[0] for row in rows[1:]] == ["Ravi Kumar"]


def test_excel_keeps_formula_text_as_text(people):
    uid = next(u["id"] for u in people.get("/api/admin/users").json()["items"] if u["name"] == "Priya Shah")
    people.patch(f"/api/admin/users/{uid}", json={"student_id": "=1+2"})
    r = people.get("/api/admin/users/export", params={"format": "xlsx"})
    assert b"<f>" not in r.content.replace(b"<font>", b"")  # no formula cell anywhere
    assert any("=1+2" in row for row in sheet(r))


def test_times_use_the_viewers_time_zone(people):
    utc = sheet(people.get("/api/admin/users/export", params={"format": "xlsx"}))[1][-1]
    ist = sheet(people.get("/api/admin/users/export", params={"format": "xlsx", "tz_offset": -330}))[1][-1]
    assert utc != ist and len(ist) == len("2026-12-08 14:05")


def test_teams_excel_one_row_per_person_and_empty_teams(people):
    rows = sheet(people.get("/api/admin/teams/export", params={"format": "xlsx"}))
    assert rows[0][:3] == ["Team code", "Join code", "Team"]
    by_team = {}
    for row in rows[1:]:
        by_team.setdefault(row[2], []).append(row[7])
    assert by_team == {"Code Crushers": ["Anu Rao"], "Empty Team": [None]}


@pytest.mark.parametrize("path", ["/api/admin/users/export", "/api/admin/teams/export"])
def test_pdf_download(people, path):
    r = people.get(path, params={"format": "pdf"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF") and ".pdf" in r.headers["content-disposition"]


def test_unknown_format_is_rejected(people):
    assert people.get("/api/admin/users/export", params={"format": "docx"}).status_code == 422
    assert people.get("/api/admin/users/export", params={"tz_offset": 99999}).status_code == 422


def test_judge_can_download_teams_but_not_candidates(people):
    add_judge(people)
    judge = sign_in("judy", JUDGE_PW)
    assert judge.get("/api/admin/teams/export", params={"format": "xlsx"}).status_code == 200
    assert judge.get("/api/admin/users/export", params={"format": "xlsx"}).status_code == 403
