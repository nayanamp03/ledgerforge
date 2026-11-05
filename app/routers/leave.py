"""Leave endpoints (Task 6 / LF-06)."""
from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..errors import not_found
from ..models import Employee, LeaveBalance, LeaveRequest
from ..schemas import LeaveApplyIn, LeaveBalanceOut, LeaveRequestOut, Page
from ..services import leave as svc
from ..security import get_caller, require_roles, ensure_owner_or_hr

router = APIRouter(tags=["leave"])


@router.post("/leave-requests", response_model=LeaveRequestOut, status_code=201, summary="Apply for leave (starts as Pending)")
def apply_for_leave(
    body: LeaveApplyIn,
    db: Session = Depends(get_db),
    caller=Depends(get_caller),
):
    if caller.role == "EMPLOYEE" and caller.employee_id != body.employee_id:
        raise HTTPException(status_code=403, detail="You may only apply for your own leave")
    try:
        req = svc.apply_leave(db, body.employee_id, body.leave_type_code, body.start_date, body.end_date, body.reason)
        db.commit()
    except Exception:
        db.rollback()  # all or nothing
        raise
    return req


@router.get("/leave-requests", response_model=Page[LeaveRequestOut], summary="List leave requests")
def list_leave_requests(
    employee_id: str | None = Query(None, max_length=12),
    status: str | None = Query(None, description="Pending, Approved, Rejected or Cancelled"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    caller=Depends(get_caller),
):

    if caller.role == "EMPLOYEE":
        employee_id = caller.employee_id
        if employee_id is None:
            raise HTTPException(status_code=403, detail="Employee account is not linked")
    elif caller.role not in {"HR", "ADMIN"}:
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    stmt = select(LeaveRequest)
    if employee_id:
        stmt = stmt.where(LeaveRequest.employee_id == employee_id)
    if status:
        stmt = stmt.where(LeaveRequest.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(
        stmt.order_by(LeaveRequest.start_date.desc(), LeaveRequest.leave_request_id).limit(page_size).offset((page - 1) * page_size)
    ).all()
    return Page[LeaveRequestOut](items=items, total=total, page=page, page_size=page_size, pages=-(-total // page_size))


@router.get("/leave-requests/{leave_request_id}", response_model=LeaveRequestOut)
def get_leave_request(
    leave_request_id: str,
    db: Session = Depends(get_db),
    caller=Depends(get_caller),
):
    req = db.get(LeaveRequest, leave_request_id)
    if req is None:
        raise not_found("Leave request")

    if caller.role == "EMPLOYEE":
        ensure_owner_or_hr(caller, req.employee_id)
    elif caller.role not in {"HR", "ADMIN"}:
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    return req


@router.post("/leave-requests/{leave_request_id}/approve", response_model=LeaveRequestOut, summary="Approve a Pending request (reduces the balance)")
def approve(
    leave_request_id: str,
    db: Session = Depends(get_db),
    caller=Depends(require_roles("HR", "ADMIN")),
):
    try:
        req = svc.approve_leave(
            db,
            leave_request_id,
            caller.employee_id,
            decided_by_user_id=caller.user_id,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return req


@router.post("/leave-requests/{leave_request_id}/reject", response_model=LeaveRequestOut, summary="Reject a Pending request (balance unchanged)")
def reject(
    leave_request_id: str,
    db: Session = Depends(get_db),
    caller=Depends(require_roles("HR", "ADMIN")),
):
    try:
        req = svc.reject_leave(
            db,
            leave_request_id,
            caller.employee_id,
            decided_by_user_id=caller.user_id,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return req


@router.get("/employees/{employee_id}/leave-balance", response_model=LeaveBalanceOut, summary="CL, SL and EL balance")
def get_leave_balance(
    employee_id: str,
    db: Session = Depends(get_db),
    caller=Depends(get_caller),
):
    ensure_owner_or_hr(caller, employee_id)

    if db.get(Employee, employee_id) is None:
        raise not_found("Employee")

    balance = db.get(LeaveBalance, employee_id)
    if balance is None:
        raise not_found("Leave balance")

    return balance