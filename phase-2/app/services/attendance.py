"""Attendance logic (Task 6 / LF-06).

The rules are written in README.md ("Attendance and leave rules"). In short:
  PRESENT / WFH     -> 1 day present (WFH is also counted separately)
  PAID_LEAVE        -> 1 day paid leave
  ABSENT_LOP / UNPAID_LEAVE -> 1 day loss of pay
  HALF_DAY_UNPAID   -> 0.5 day present + 0.5 day loss of pay
  MISSING_CHECKOUT  -> still present (check-in proves it), overtime 0, reported separately
"""
from __future__ import annotations

from calendar import monthrange
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..errors import BusinessRuleError, not_found
from ..models import Attendance, Employee
from .workdays import count_working_days, load_holidays

HALF = Decimal("0.5")
ZERO = Decimal("0")


# ---------------------------------------------------------------- pure rules (no database)
def parse_month(month: str) -> tuple[date, date]:
    """'2026-03' -> (2026-03-01, 2026-03-31). Anything else is a 422 error."""
    try:
        year, mon = (int(part) for part in month.split("-"))
        first = date(year, mon, 1)
    except (ValueError, TypeError):
        raise BusinessRuleError("month must look like 2026-03", 422)
    return first, date(year, mon, monthrange(year, mon)[1])


def summarize(rows: list[Attendance]) -> dict:
    """Turn the attendance rows of ONE employee and ONE month into the monthly numbers."""
    out = {
        "present_days": ZERO,      # office + work from home + half days (as 0.5)
        "wfh_days": ZERO,          # the work-from-home part of present_days
        "paid_leave_days": ZERO,
        "lop_days": ZERO,          # loss-of-pay days, the number payroll needs in Task 7
        "half_days": 0,
        "late_days": 0,
        "overtime_hours": ZERO,
        "missing_checkout_days": 0,
    }
    for r in rows:
        if r.status == "PRESENT":
            out["present_days"] += 1
        elif r.status == "WFH":
            out["present_days"] += 1
            out["wfh_days"] += 1
        elif r.status == "PAID_LEAVE":
            out["paid_leave_days"] += 1
        elif r.status in ("ABSENT_LOP", "UNPAID_LEAVE"):
            out["lop_days"] += 1
        elif r.status == "HALF_DAY_UNPAID":
            out["present_days"] += HALF
            out["lop_days"] += HALF
            out["half_days"] += 1
        if r.late_flag == "Y":
            out["late_days"] += 1
        if r.data_quality_flag == "MISSING_CHECKOUT":
            out["missing_checkout_days"] += 1  # overtime stays 0 for these rows in the data
        out["overtime_hours"] += r.overtime_hours or ZERO
    return out


# ---------------------------------------------------------------- database function
def monthly_summary(db: Session, employee_id: str, month: str) -> dict:
    first, last = parse_month(month)
    if db.get(Employee, employee_id) is None:
        raise not_found("Employee")

    rows = list(
        db.scalars(
            select(Attendance).where(
                Attendance.employee_id == employee_id,
                Attendance.attendance_date.between(first, last),
            )
        )
    )
    working_days = count_working_days(first, last, load_holidays(db, first, last))
    result = {"employee_id": employee_id, "month": month, "working_days": working_days, "days_recorded": len(rows)}
    result.update(summarize(rows))
    return result