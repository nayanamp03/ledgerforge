"""Leave logic (Task 6 / LF-06): apply, approve, reject, and the balance rules.

Rules (also written in README.md):
  * A request starts Pending and can become Approved or Rejected. Only Pending requests can change.
  * Days are WORKING days: weekdays minus company holidays.
    Exception: maternity leave (ML) counts every weekday, holidays included (26 weeks = 130 weekdays).
  * CL, SL and EL have a balance. Approving reduces it; a request is refused when the balance is too small.
  * LOP is unpaid and has no balance. ML and BL have no balance column, so they are checked against
    the quota in leave_types.
  * The balance table is a snapshot of ONE financial year; a request must fall inside that year.

Like salary.py, these functions only flush. The router (or test) commits.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..errors import BusinessRuleError, not_found
from ..models import Employee, LeaveBalance, LeaveRequest, LeaveType
from .workdays import count_working_days, load_holidays

PENDING, APPROVED, REJECTED = "Pending", "Approved", "Rejected"

# leave type -> (column that counts days used, column that holds the balance)
BALANCE_COLUMNS = {
    "CL": ("cl_used", "cl_balance"),
    "SL": ("sl_used", "sl_balance"),
    "EL": ("el_used_fy", "el_balance"),
}
HOLIDAYS_COUNT_AS_LEAVE = {"ML"}  # statutory 26 weeks = 130 weekdays, holidays are not given back


# ---------------------------------------------------------------- pure rules (no database)
def count_leave_days(leave_type: str, start: date, end: date, holidays: set[date]) -> Decimal:
    """Days a request uses. Weekends and holidays are never counted (except holidays inside maternity leave)."""
    if leave_type in HOLIDAYS_COUNT_AS_LEAVE:
        holidays = set()
    return Decimal(count_working_days(start, end, holidays))


def financial_year_range(financial_year: str) -> tuple[date, date]:
    """'FY2026-27' -> (2026-04-01, 2027-03-31)."""
    start_year = int(financial_year[2:6])
    return date(start_year, 4, 1), date(start_year + 1, 3, 31)


# ---------------------------------------------------------------- helpers
def _request_or_404(db: Session, request_id: str) -> LeaveRequest:
    req = db.get(LeaveRequest, request_id)
    if req is None:
        raise not_found("Leave request")
    return req


def _next_request_id(db: Session) -> str:
    top = db.scalar(select(func.max(LeaveRequest.leave_request_id)))
    return f"LR-{(int(top.split('-')[1]) + 1 if top else 1):06d}"


def _balance_row_for(db: Session, employee_id: str, leave_type: str, start: date, end: date, days: Decimal):
    """Refuse the request when the balance or quota is not enough. Returns the balance row for CL/SL/EL, else None."""
    if leave_type == "LOP":
        return None  # unpaid leave: nothing to run out of

    if leave_type not in BALANCE_COLUMNS:  # ML, BL: compare with the quota in leave_types
        quota = db.get(LeaveType, leave_type).annual_quota_days
        if days > quota:
            raise BusinessRuleError(f"{leave_type} allows at most {quota} days, request needs {days}")
        return None

    balance = db.get(LeaveBalance, employee_id)
    if balance is None:
        raise BusinessRuleError(f"No leave balance on record for {employee_id}")
    fy_start, fy_end = financial_year_range(balance.financial_year)
    if start < fy_start or end > fy_end:
        raise BusinessRuleError(f"{leave_type} balance is only kept for {balance.financial_year} ({fy_start} to {fy_end})")
    available = getattr(balance, BALANCE_COLUMNS[leave_type][1])
    if available < days:
        raise BusinessRuleError(f"Not enough {leave_type} balance: {available} day(s) left, request needs {days}")
    return balance


# ---------------------------------------------------------------- write
def apply_leave(
    db: Session,
    employee_id: str,
    leave_type_code: str,
    start_date: date,
    end_date: date,
    reason: str | None = None,
    applied_on: date | None = None,
) -> LeaveRequest:
    """Create a Pending request. Does NOT commit (the caller does)."""
    emp = db.get(Employee, employee_id)
    if emp is None:
        raise not_found("Employee")
    if db.get(LeaveType, leave_type_code) is None:
        raise BusinessRuleError(f"Unknown leave type {leave_type_code}")
    if end_date < start_date:
        raise BusinessRuleError("end_date cannot be before start_date")
    if emp.exit_date is not None and end_date > emp.exit_date:
        raise BusinessRuleError("Leave cannot run past the employee's exit date", 409)

    days = count_leave_days(leave_type_code, start_date, end_date, load_holidays(db, start_date, end_date))
    if days <= 0:
        raise BusinessRuleError("These dates contain no working days (weekend or holiday only)")

    clash = db.scalar(
        select(LeaveRequest.leave_request_id).where(
            LeaveRequest.employee_id == employee_id,
            LeaveRequest.status.in_([PENDING, APPROVED]),
            LeaveRequest.start_date <= end_date,
            LeaveRequest.end_date >= start_date,
        )
    )
    if clash:
        raise BusinessRuleError(f"Overlaps with leave request {clash}", 409)

    _balance_row_for(db, employee_id, leave_type_code, start_date, end_date, days)

    req = LeaveRequest(
        leave_request_id=_next_request_id(db),
        employee_id=employee_id,
        leave_type_code=leave_type_code,
        start_date=start_date,
        end_date=end_date,
        days=days,
        reason=reason,
        status=PENDING,
        applied_on=applied_on or date.today(),
        approver_id=None,
        decided_on=None,
    )
    db.add(req)
    db.flush()
    return req


def _pending_request_and_approver(
    db: Session,
    request_id: str,
    approver_id: str | None,
) -> LeaveRequest:
    req = _request_or_404(db, request_id)

    if req.status != PENDING:
        raise BusinessRuleError(
            f"Only Pending requests can be decided; this one is {req.status}",
            409,
        )

    if approver_id is not None:
        if db.get(Employee, approver_id) is None:
            raise not_found("Approver")

        if approver_id == req.employee_id:
            raise BusinessRuleError("Nobody can decide their own leave request")

    return req

def approve_leave(
    db: Session,
    request_id: str,
    approver_id: str | None = None,
    decided_on: date | None = None,
    decided_by_user_id: str | None = None,
) -> LeaveRequest:
    """Approve a Pending request and reduce the balance. Does NOT commit."""
    req = _pending_request_and_approver(db, request_id, approver_id)

    # Check the balance AGAIN: other requests may have used it since this one was applied.
    balance = _balance_row_for(db, req.employee_id, req.leave_type_code, req.start_date, req.end_date, req.days)
    if balance is not None:
        used_col, balance_col = BALANCE_COLUMNS[req.leave_type_code]
        setattr(balance, used_col, getattr(balance, used_col) + req.days)
        setattr(balance, balance_col, getattr(balance, balance_col) - req.days)

    req.status = APPROVED
    
    req.approver_id = approver_id
    req.decided_by_user_id = decided_by_user_id
    req.decided_on = decided_on or date.today()
    db.flush()
    return req


def reject_leave(
    db: Session,
    request_id: str,
    approver_id: str | None = None,
    decided_on: date | None = None,
    decided_by_user_id: str | None = None,
) -> LeaveRequest:
    """Reject a Pending request. The balance is not touched. Does NOT commit."""
    req = _pending_request_and_approver(db, request_id, approver_id)
    req.status = REJECTED
    req.approver_id = approver_id
    req.decided_by_user_id = decided_by_user_id
    req.decided_on = decided_on or date.today()
    db.flush()
    return req