"""Task 6: leave. Apply, approve, reject, balances, and the day-counting rules."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.errors import BusinessRuleError
from app.models import Holiday, LeaveRequest
from app.services.leave import (
    apply_leave,
    approve_leave,
    count_leave_days,
    financial_year_range,
    reject_leave,
)

EMP = "EMP-0004"  # has CL 12, SL 6 used / 6 left, in FY2026-27
BOSS = "EMP-0002"  # somebody else who may decide


def apply(client, **over):
    body = {"employee_id": EMP, "leave_type_code": "CL", "start_date": "2026-11-02", "end_date": "2026-11-03", **over}
    return client.post("/leave-requests", json=body)


def balance(client, employee_id=EMP):
    return client.get(f"/employees/{employee_id}/leave-balance").json()


# ------------------------------------------------------------------ day counting
def test_day_counting_reproduces_the_days_column_of_every_request_in_the_data(db):
    holidays = set(db.scalars(select(Holiday.holiday_date)))
    requests = list(db.scalars(select(LeaveRequest)))
    assert len(requests) == 3441
    wrong = [r.leave_request_id for r in requests if count_leave_days(r.leave_type_code, r.start_date, r.end_date, holidays) != r.days]
    assert wrong == []


def test_maternity_leave_counts_every_weekday_even_holidays():
    holidays = {date(2026, 9, 14)}
    assert count_leave_days("CL", date(2026, 9, 14), date(2026, 9, 14), holidays) == 0
    assert count_leave_days("ML", date(2026, 9, 14), date(2026, 9, 14), holidays) == 1


def test_financial_year_range():
    assert financial_year_range("FY2026-27") == (date(2026, 4, 1), date(2027, 3, 31))


# ------------------------------------------------------------------ apply
def test_apply_creates_a_pending_request_and_skips_weekends_and_holidays(client):
    r = apply(client, start_date="2026-09-11", end_date="2026-09-15")  # Fri, Sat, Sun, Mon (holiday), Tue
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "Pending" and Decimal(body["days"]) == 2
    assert body["approver_id"] is None and body["decided_on"] is None
    assert body["leave_request_id"].startswith("LR-")


def test_apply_does_not_change_the_balance(client):
    before = balance(client)
    assert apply(client).status_code == 201
    assert balance(client) == before


def test_new_ids_keep_counting_up(client):
    first = apply(client).json()["leave_request_id"]
    second = apply(client, start_date="2026-11-09", end_date="2026-11-09").json()["leave_request_id"]
    assert int(second[3:]) == int(first[3:]) + 1


@pytest.mark.parametrize(
    "change, status",
    [
        ({"start_date": "2026-11-05", "end_date": "2026-11-02"}, 422),  # end before start
        ({"start_date": "2026-10-03", "end_date": "2026-10-04"}, 422),  # a weekend only
        ({"leave_type_code": "XX"}, 422),  # unknown leave type
        ({"employee_id": "EMP-9999"}, 404),  # unknown employee
        ({"start_date": "2026-11-02", "end_date": "2026-11-18"}, 422),  # 13 days, only 12 CL left
        ({"leave_type_code": "SL", "start_date": "2026-12-01", "end_date": "2026-12-09"}, 422),  # 7 days, 6 SL left
        ({"start_date": "2026-02-02", "end_date": "2026-02-03"}, 422),  # outside the balance's financial year
        ({"leave_type_code": "BL", "start_date": "2026-11-09", "end_date": "2026-11-12"}, 422),  # 4 days, quota 3
        ({"unknown_field": 1}, 422),
        ({"start_date": "tomorrow"}, 422),
    ],
)
def test_bad_applications_are_refused_and_save_nothing(client, change, status):
    before = client.get("/leave-requests", params={"employee_id": EMP}).json()["total"]
    assert apply(client, **change).status_code == status
    assert client.get("/leave-requests", params={"employee_id": EMP}).json()["total"] == before


def test_overlapping_requests_are_a_conflict(client):
    assert apply(client).status_code == 201
    assert apply(client, start_date="2026-11-03", end_date="2026-11-04").status_code == 409


def test_a_rejected_request_does_not_block_the_dates(client):
    rid = apply(client).json()["leave_request_id"]
    assert client.post(f"/leave-requests/{rid}/reject", json={"approver_id": BOSS}).status_code == 200
    assert apply(client).status_code == 201


def test_unpaid_leave_has_no_balance_limit(client):
    r = apply(client, leave_type_code="LOP", start_date="2026-12-14", end_date="2027-01-29")
    assert r.status_code == 201 and Decimal(r.json()["days"]) > 12


def test_leave_cannot_run_past_the_exit_date(client, db):
    from app.models import Employee

    gone = db.scalar(select(Employee).where(Employee.exit_date.is_not(None)).limit(1))
    r = apply(client, employee_id=gone.employee_id, leave_type_code="LOP", start_date="2030-01-07", end_date="2030-01-08")
    assert r.status_code == 409


# ------------------------------------------------------------------ approve and reject
def test_approving_reduces_the_balance_by_the_working_days(client):
    before = balance(client)
    rid = apply(client, start_date="2026-09-11", end_date="2026-09-15").json()["leave_request_id"]  # 2 working days
    r = client.post(f"/leave-requests/{rid}/approve", json={"approver_id": BOSS})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "Approved" and body["approver_id"] == BOSS and body["decided_on"] is not None
    after = balance(client)
    assert Decimal(after["cl_used"]) == Decimal(before["cl_used"]) + 2
    assert Decimal(after["cl_balance"]) == Decimal(before["cl_balance"]) - 2
    assert after["sl_balance"] == before["sl_balance"]  # other types untouched


@pytest.mark.parametrize("kind, used, left", [("SL", "sl_used", "sl_balance")])
def test_sick_leave_uses_its_own_balance(client, kind, used, left):
    before = balance(client)
    rid = apply(client, leave_type_code=kind, start_date="2026-11-02", end_date="2026-11-04").json()["leave_request_id"]
    client.post(f"/leave-requests/{rid}/approve", json={"approver_id": BOSS})
    after = balance(client)
    assert Decimal(after[used]) == Decimal(before[used]) + 3 and Decimal(after[left]) == Decimal(before[left]) - 3


def test_rejecting_leaves_the_balance_alone(client):
    before = balance(client)
    rid = apply(client).json()["leave_request_id"]
    r = client.post(f"/leave-requests/{rid}/reject", json={"approver_id": BOSS})
    assert r.status_code == 200 and r.json()["status"] == "Rejected"
    assert balance(client) == before


def test_only_pending_requests_can_be_decided(client):
    rid = apply(client).json()["leave_request_id"]
    assert client.post(f"/leave-requests/{rid}/approve", json={"approver_id": BOSS}).status_code == 200
    assert client.post(f"/leave-requests/{rid}/approve", json={"approver_id": BOSS}).status_code == 409
    assert client.post(f"/leave-requests/{rid}/reject", json={"approver_id": BOSS}).status_code == 409


def test_an_approved_request_is_not_charged_twice(client):
    rid = apply(client).json()["leave_request_id"]
    client.post(f"/leave-requests/{rid}/approve", json={"approver_id": BOSS})
    once = balance(client)
    client.post(f"/leave-requests/{rid}/approve", json={"approver_id": BOSS})  # refused with 409
    assert balance(client) == once


def test_nobody_decides_their_own_request(client):
    rid = apply(client).json()["leave_request_id"]
    assert client.post(f"/leave-requests/{rid}/approve", json={"approver_id": EMP}).status_code == 422
    assert client.get(f"/leave-requests/{rid}").json()["status"] == "Pending"


def test_unknown_request_or_approver_is_404(client):
    rid = apply(client).json()["leave_request_id"]
    assert client.post("/leave-requests/LR-999999/approve", json={"approver_id": BOSS}).status_code == 404
    assert client.post(f"/leave-requests/{rid}/approve", json={"approver_id": "EMP-9999"}).status_code == 404
    assert client.post(f"/leave-requests/{rid}/approve", json={}).status_code == 422


def test_the_balance_is_checked_again_at_approval(client):
    """Two requests each fit the balance alone; together they do not. The second approval must fail and change nothing."""
    first = apply(client, start_date="2026-11-02", end_date="2026-11-10").json()["leave_request_id"]  # 7 days
    second = apply(client, start_date="2026-11-16", end_date="2026-11-24").json()["leave_request_id"]  # 7 days (12 CL in total)
    assert client.post(f"/leave-requests/{first}/approve", json={"approver_id": BOSS}).status_code == 200
    after_first = balance(client)
    r = client.post(f"/leave-requests/{second}/approve", json={"approver_id": BOSS})
    assert r.status_code == 422 and "Not enough CL" in r.json()["detail"]
    assert balance(client) == after_first
    assert client.get(f"/leave-requests/{second}").json()["status"] == "Pending"


def test_service_functions_only_flush_the_caller_commits(db):
    req = apply_leave(db, EMP, "CL", date(2026, 11, 2), date(2026, 11, 3), applied_on=date(2026, 10, 28))
    assert req.status == "Pending" and req.applied_on == date(2026, 10, 28)
    approve_leave(db, req.leave_request_id, BOSS, decided_on=date(2026, 10, 29))
    assert req.decided_on == date(2026, 10, 29)
    db.rollback()  # nothing was committed
    assert db.get(LeaveRequest, req.leave_request_id) is None


def test_service_raises_business_rule_errors(db):
    with pytest.raises(BusinessRuleError):
        reject_leave(db, "LR-000001", EMP)  # a request from the data that is not Pending


# ------------------------------------------------------------------ reading
def test_balance_endpoint(client):
    b = balance(client)
    assert b["financial_year"] == "FY2026-27" and Decimal(b["cl_balance"]) == 12
    assert client.get("/employees/EMP-9999/leave-balance").status_code == 404


def test_list_filters_and_pagination(client):
    pending = client.get("/leave-requests", params={"status": "Pending", "page_size": 5}).json()
    assert pending["total"] == 34 and len(pending["items"]) == 5 and pending["pages"] == 7
    assert all(i["status"] == "Pending" for i in pending["items"])
    assert client.get("/leave-requests", params={"page_size": 101}).status_code == 422
    assert client.get("/leave-requests/LR-999999").status_code == 404


def test_history_is_loaded_with_the_right_totals(client):
    assert client.get("/leave-requests").json()["total"] == 3441
