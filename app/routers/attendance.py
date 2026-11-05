"""Attendance endpoints (Task 6 / LF-06)."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..errors import not_found
from ..models import Attendance, Employee
from ..schemas import AttendanceOut, MonthlySummaryOut
from ..services import attendance as svc
from ..security import get_caller, require_roles, ensure_owner_or_hr

router = APIRouter(prefix="/employees/{employee_id}/attendance", tags=["attendance"])

MONTH = Query(..., description="Month as YYYY-MM, for example 2026-03")


@router.get("", response_model=list[AttendanceOut], summary="Day-by-day attendance for one month")
def get_attendance(
    employee_id: str,
    month: str = MONTH,
    db: Session = Depends(get_db),
    caller=Depends(get_caller),
):
    ensure_owner_or_hr(caller, employee_id)
    first, last = svc.parse_month(month)  # 422 for a bad month
    if db.get(Employee, employee_id) is None:
        raise not_found("Employee")
    stmt = (
        select(Attendance)
        .where(Attendance.employee_id == employee_id, Attendance.attendance_date.between(first, last))
        .order_by(Attendance.attendance_date)
    )
    return db.scalars(stmt).all()


@router.get("/summary", response_model=MonthlySummaryOut, summary="Monthly summary: present, WFH, leave, loss of pay, late, overtime")
def get_summary(
    employee_id: str,
    month: str = MONTH,
    db: Session = Depends(get_db),
    caller=Depends(get_caller),
):
    ensure_owner_or_hr(caller, employee_id)
    return svc.monthly_summary(db, employee_id, month)