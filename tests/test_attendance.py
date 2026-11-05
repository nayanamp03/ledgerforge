"""Task 6: the monthly summary must equal a count done by hand from attendance.csv.

The expected numbers below were counted from the raw rows (see docs/evidence/hand_count_table.md),
NOT calculated by the program. working_days was counted from a calendar, not from the rows.
"""
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.errors import BusinessRuleError
from app.services.attendance import monthly_summary, parse_month, summarize

HAND_COUNTS = [
    # A plain month: one paid-leave day, one late day, overtime on five days.
    ("EMP-0041", "2025-09", dict(
        working_days=22, days_recorded=22, present_days=Decimal("21"), wfh_days=Decimal("0"),
        paid_leave_days=Decimal("1"), lop_days=Decimal("0"), half_days=0, late_days=1,
        overtime_hours=Decimal("6.5"), missing_checkout_days=0,
    )),
    # A missing check-out, a work-from-home month, and 1 May 2026 (Labour Day) is a holiday.
    ("EMP-0144", "2026-05", dict(
        working_days=20, days_recorded=20, present_days=Decimal("20"), wfh_days=Decimal("4"),
        paid_leave_days=Decimal("0"), lop_days=Decimal("0"), half_days=0, late_days=2,
        overtime_hours=Decimal("0"), missing_checkout_days=1,
    )),
    # One absent (loss-of-pay) day, and two holidays in April 2025 (14th and 18th).
    ("EMP-0029", "2025-04", dict(
        working_days=20, days_recorded=20, present_days=Decimal("19"), wfh_days=Decimal("7"),
        paid_leave_days=Decimal("0"), lop_days=Decimal("1"), half_days=0, late_days=7,
        overtime_hours=Decimal("0"), missing_checkout_days=0,
    )),
]


@pytest.mark.parametrize("employee_id, month, expected", HAND_COUNTS)
def test_monthly_summary_matches_hand_count(db, employee_id, month, expected):
    result = monthly_summary(db, employee_id, month)
    for key, value in expected.items():
        assert result[key] == value, f"{key}: program says {result[key]}, hand count says {value}"


@pytest.mark.parametrize("employee_id, month, expected", HAND_COUNTS)
def test_api_summary_matches_hand_count(client, auth_headers, employee_id, month, expected):
    r = client.get(
        f"/employees/{employee_id}/attendance/summary",
        params={"month": month},
        headers=auth_headers("HR"),
    )
    assert r.status_code == 200
    body = r.json()
    for key, value in expected.items():
        assert Decimal(str(body[key])) == Decimal(str(value)), key


# ------------------------------------------------------------------ the rules, with tiny made-up rows
def row(status, late="N", overtime="0", flag=None):
    return SimpleNamespace(status=status, late_flag=late, overtime_hours=Decimal(overtime), data_quality_flag=flag)


def test_half_day_counts_half_present_and_half_loss_of_pay():
    out = summarize([row("HALF_DAY_UNPAID")])
    assert out["present_days"] == Decimal("0.5") and out["lop_days"] == Decimal("0.5") and out["half_days"] == 1


def test_wfh_counts_as_present_and_is_also_shown_separately():
    out = summarize([row("PRESENT"), row("WFH"), row("WFH")])
    assert out["present_days"] == 3 and out["wfh_days"] == 2


def test_absent_and_unpaid_leave_are_loss_of_pay_but_paid_leave_is_not():
    out = summarize([row("ABSENT_LOP"), row("UNPAID_LEAVE"), row("PAID_LEAVE")])
    assert out["lop_days"] == 2 and out["paid_leave_days"] == 1 and out["present_days"] == 0


def test_missing_checkout_is_present_with_no_overtime_and_is_reported():
    out = summarize([row("PRESENT", flag="MISSING_CHECKOUT")])
    assert out["present_days"] == 1 and out["lop_days"] == 0 and out["overtime_hours"] == 0
    assert out["missing_checkout_days"] == 1


def test_late_and_overtime_are_added_up():
    out = summarize([row("PRESENT", late="Y", overtime="1.5"), row("PRESENT", overtime="2.0"), row("PRESENT", late="Y")])
    assert out["late_days"] == 2 and out["overtime_hours"] == Decimal("3.5")


def test_an_empty_month_gives_zeros():
    out = summarize([])
    assert out["present_days"] == 0 and out["overtime_hours"] == 0


# ------------------------------------------------------------------ month text and errors
def test_parse_month_gives_first_and_last_day():
    assert str(parse_month("2026-02")[1]) == "2026-02-28"
    assert str(parse_month("2028-02")[1]) == "2028-02-29"  # leap year


@pytest.mark.parametrize("bad", ["2026-13", "abc", "2026", "2026-00", "", "2026-3-1"])
def test_bad_month_is_422(bad):
    with pytest.raises(BusinessRuleError) as err:
        parse_month(bad)
    assert err.value.status_code == 422


def test_api_errors(client, auth_headers):
    hr = auth_headers("HR")
    assert client.get("/employees/EMP-0041/attendance/summary", params={"month": "2026-13"}, headers=hr).status_code == 422
    assert client.get("/employees/EMP-0041/attendance/summary", headers=hr).status_code == 422  # month is required
    assert client.get("/employees/EMP-9999/attendance/summary", params={"month": "2025-09"}, headers=hr).status_code == 404
    assert client.get("/employees/EMP-9999/attendance", params={"month": "2025-09"}, headers=hr).status_code == 404


def test_api_lists_the_days_in_date_order(client, auth_headers):
    rows = client.get(
        "/employees/EMP-0041/attendance",
        params={"month": "2025-09"},
        headers=auth_headers("HR"),
    ).json()
    assert len(rows) == 22
    dates = [r["attendance_date"] for r in rows]
    assert dates == sorted(dates) and dates[0] == "2025-09-01" and dates[-1] == "2025-09-30"
    assert "date_of_birth" not in rows[0]


def test_a_missing_checkout_row_shows_no_hours(client, auth_headers):
    rows = client.get(
        "/employees/EMP-0144/attendance",
        params={"month": "2026-05"},
        headers=auth_headers("HR"),
    ).json()
    flagged = [r for r in rows if r["data_quality_flag"] == "MISSING_CHECKOUT"]
    assert len(flagged) == 1 and flagged[0]["check_out"] is None and flagged[0]["hours_worked"] is None


def test_a_month_with_no_rows_is_zero_not_an_error(client, auth_headers):
    body = client.get(
        "/employees/EMP-0041/attendance/summary",
        params={"month": "2030-01"},
        headers=auth_headers("HR"),
    ).json()
    assert body["days_recorded"] == 0 and Decimal(body["present_days"]) == 0 and body["working_days"] == 23