"""Task 1 tests (the two from the starter project) + the Task 2 level-up question."""
from datetime import date, timedelta

import pytest


@pytest.fixture(autouse=True)
def authenticate_as_hr(client, auth_headers):
    client.headers.update(auth_headers("HR"))


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_departments_after_seed(client):
    r = client.get("/departments")
    assert r.status_code == 200 and len(r.json()) == 11
    assert client.get("/departments/D99").status_code == 404


def test_who_was_in_department_d05_on_2025_06_30(client):
    r = client.get("/departments/D05/members", params={"on": "2025-06-30"})
    assert r.status_code == 200
    members = r.json()
    assert len(members) == 10  # hand-checked against employee_assignments.csv
    assert len({m["employee_id"] for m in members}) == 10  # nobody counted twice
    assert client.get("/departments/D99/members").status_code == 404


def test_department_history_changes_after_a_transfer(client):
    emp = client.get("/employees", params={"department_id": "D05", "page_size": 1}).json()["items"][0]
    r = client.patch(f"/employees/{emp['employee_id']}", json={"department_id": "D01", "role_id": "R002"})
    assert r.status_code == 200, r.text
    today, yesterday = date.today(), date.today() - timedelta(days=1)
    ids = lambda dept, on: {m["employee_id"] for m in client.get(f"/departments/{dept}/members", params={"on": on.isoformat()}).json()}
    assert emp["employee_id"] in ids("D05", yesterday) and emp["employee_id"] not in ids("D05", today)
    assert emp["employee_id"] in ids("D01", today)