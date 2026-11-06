
"""Task 4: employee and team API."""
from datetime import date

import pytest
from sqlalchemy import func, select

from app.models import Employee, EmployeeAssignment

NEW = {
    "first_name": "Asha", "last_name": "Menon", "work_email": "asha.menon@znova-demo.example",
    "hire_date": "2026-10-01", "department_id": "D01", "role_id": "R002",
}


def test_list_default_hides_people_who_left(client, auth_headers):
    headers = auth_headers("HR")
    body = client.get("/employees", headers=headers).json()
    assert body["total"] == 441 and body["page"] == 1 and len(body["items"]) == 20
    assert client.get("/employees", params={"include_exited": True}, headers=headers).json()["total"] == 745


def test_pagination(client, auth_headers):
    headers = auth_headers("HR")
    p1 = client.get("/employees", params={"page_size": 10}, headers=headers).json()
    p2 = client.get("/employees", params={"page_size": 10, "page": 2}, headers=headers).json()
    assert p1["pages"] == 45 and len(p1["items"]) == 10
    assert {e["employee_id"] for e in p1["items"]}.isdisjoint({e["employee_id"] for e in p2["items"]})
    assert client.get("/employees", params={"page_size": 101}, headers=headers).status_code == 422
    assert client.get("/employees", params={"page": 0}, headers=headers).status_code == 422
    assert client.get("/employees", params={"page": 999}, headers=headers).json()["items"] == []


def test_search_and_department_filter(client, db, auth_headers):
    headers = auth_headers("HR")
    hit = client.get("/employees", params={"q": "ganesh", "include_exited": True}, headers=headers).json()
    assert hit["total"] >= 1 and all("ganesh" in e["full_name"].lower() or "ganesh" in e["work_email"] for e in hit["items"])
    d05 = client.get("/employees", params={"department_id": "D05"}, headers=headers).json()["total"]
    expected = db.scalar(select(func.count()).select_from(Employee).where(Employee.department_id == "D05", Employee.exit_date.is_(None)))
    assert d05 == expected > 0
    assert client.get("/employees", params={"q": "x"}, headers=headers).status_code == 422
    assert client.get("/employees", params={"q": "100%"}, headers=headers).json()["total"] == 0


def test_no_sensitive_field_in_lists_or_detail(client, auth_headers):
    headers = auth_headers("HR")
    item = client.get("/employees", headers=headers).json()["items"][0]
    assert "date_of_birth" not in item
    assert "date_of_birth" not in client.get(f"/employees/{item['employee_id']}", headers=headers).json()


def test_get_one_and_404(client, auth_headers):
    headers = auth_headers("HR")
    r = client.get("/employees/EMP-0002", headers=headers)
    assert r.status_code == 200 and r.json()["full_name"] == "Jatin Jayaraman"
    assert client.get("/employees/EMP-9999", headers=headers).status_code == 404


def test_create_employee_returns_201_and_starts_assignment_history(client, db, auth_headers):
    r = client.post("/employees", json=NEW, headers=auth_headers("HR"))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["employee_id"] == "EMP-0746" and body["full_name"] == "Asha Menon" and body["employment_status"] == "Active"
    a = db.scalars(select(EmployeeAssignment).where(EmployeeAssignment.employee_id == "EMP-0746")).all()
    assert len(a) == 1 and a[0].change_reason == "Joining" and a[0].effective_to is None


@pytest.mark.parametrize(
    "change",
    [
        {"work_email": "not-an-email"},
        {"hire_date": "yesterday"},
        {"first_name": ""},
        {"gender": "Robot"},
        {"unknown_field": 1},
        {"date_of_birth": "2026-01-01"},
    ],
)
def test_create_bad_input_is_422(client, auth_headers, change):
    assert client.post("/employees", json={**NEW, **change}, headers=auth_headers("HR")).status_code == 422


def test_create_missing_required_field_is_422(client, auth_headers):
    body = {k: v for k, v in NEW.items() if k != "role_id"}
    assert client.post("/employees", json=body, headers=auth_headers("HR")).status_code == 422


def test_create_with_bad_references_is_422(client, auth_headers):
    headers = auth_headers("HR")
    assert client.post("/employees", json={**NEW, "department_id": "D99"}, headers=headers).status_code == 422
    assert client.post("/employees", json={**NEW, "role_id": "R999"}, headers=headers).status_code == 422
    assert client.post("/employees", json={**NEW, "role_id": "R047"}, headers=headers).status_code == 422
    assert client.post("/employees", json={**NEW, "manager_id": "EMP-9999"}, headers=headers).status_code == 422


def test_create_duplicate_email_is_409(client, auth_headers):
    headers = auth_headers("HR")
    assert client.post("/employees", json=NEW, headers=headers).status_code == 201
    assert client.post("/employees", json=NEW, headers=headers).status_code == 409


def test_patch_changes_only_what_is_sent(client, auth_headers):
    r = client.patch(
        "/employees/EMP-0002",
        json={"last_name": "Iyer", "work_mode": "Onsite"},
        headers=auth_headers("HR"),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["full_name"] == "Jatin Iyer" and body["work_mode"] == "Onsite" and body["department_id"] == "D08"


def test_patch_rejects_bad_requests(client, auth_headers):
    headers = auth_headers("HR")
    assert client.patch("/employees/EMP-0002", json={}, headers=headers).status_code == 422
    assert client.patch("/employees/EMP-0002", json={"hire_date": "2020-01-01"}, headers=headers).status_code == 422
    assert client.patch("/employees/EMP-9999", json={"last_name": "X"}, headers=headers).status_code == 404
    assert client.patch("/employees/EMP-0002", json={"manager_id": "EMP-0002"}, headers=headers).status_code == 422


def test_patch_cannot_create_a_reporting_loop(client, auth_headers):
    headers = auth_headers("HR")
    report = client.get("/employees", params={"page_size": 100}, headers=headers).json()["items"]
    emp = next(
        e for e in report
        if e["manager_id"]
        and client.get(f"/employees/{e['manager_id']}/team", headers=headers).json()["team_size"] > 0
    )
    boss = emp["manager_id"]
    assert client.patch(
        f"/employees/{boss}",
        json={"manager_id": emp["employee_id"]},
        headers=headers,
    ).status_code == 422


def test_patch_manager_change_is_recorded_in_history(client, db, auth_headers):
    emp = db.get(Employee, "EMP-0002")
    new_mgr = next(
        m for m in db.scalars(
            select(Employee).where(
                Employee.exit_date.is_(None),
                Employee.employee_id != "EMP-0002",
            )
        )
        if m.manager_id != emp.employee_id and m.employee_id != emp.manager_id
    )
    assert client.patch(
        "/employees/EMP-0002",
        json={"manager_id": new_mgr.employee_id},
        headers=auth_headers("HR"),
    ).status_code == 200
    db.expire_all()
    rows = db.scalars(
        select(EmployeeAssignment)
        .where(EmployeeAssignment.employee_id == "EMP-0002")
        .order_by(EmployeeAssignment.effective_from)
    ).all()
    open_rows = [r for r in rows if r.effective_to is None]
    assert len(open_rows) == 1 and open_rows[0].manager_id == new_mgr.employee_id and open_rows[0].change_reason == "Manager Change"


def test_soft_delete_keeps_the_row_and_sets_exit_date(client, db, auth_headers):
    headers = auth_headers("HR")
    r = client.delete("/employees/EMP-0002", params={"exit_date": "2026-10-15"}, headers=headers)
    assert r.status_code == 200 and r.json()["exit_date"] == "2026-10-15" and r.json()["employment_status"] == "Terminated"
    db.expire_all()
    assert db.get(Employee, "EMP-0002") is not None
    assert client.get("/employees", headers=headers).json()["total"] == 440
    assert client.get("/employees/EMP-0002", headers=headers).status_code == 200
    assert client.delete("/employees/EMP-0002", headers=headers).status_code == 409
    assert client.delete("/employees/EMP-9999", headers=headers).status_code == 404
    assert client.delete("/employees/EMP-0003", params={"exit_date": "1990-01-01"}, headers=headers).status_code in (409, 422)


def test_team_lists_direct_reports_and_hides_leavers_by_default(client, db, auth_headers):
    headers = auth_headers("HR")
    row = db.execute(
        select(Employee.manager_id).where(Employee.exit_date.is_not(None), Employee.manager_id.is_not(None)).limit(1)
    ).scalar_one()
    everyone = db.scalars(select(Employee).where(Employee.manager_id == row)).all()
    current = [e for e in everyone if e.exit_date is None]
    r = client.get(f"/employees/{row}/team", headers=headers).json()
    assert r["team_size"] == len(current) and all(m["exit_date"] is None for m in r["members"])
    assert all(m["manager_id"] == row for m in r["members"])
    assert client.get(f"/employees/{row}/team", params={"include_exited": True}, headers=headers).json()["team_size"] == len(everyone)
    assert client.get("/employees/EMP-9999/team", headers=headers).status_code == 404
