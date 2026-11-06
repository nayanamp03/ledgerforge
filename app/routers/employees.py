"""Employee and team endpoints (Task 4 / LF-04)."""
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..errors import BusinessRuleError
from ..models import Employee
from ..schemas import EmployeeCreate, EmployeeDetail, EmployeeListItem, EmployeeUpdate, Page, TeamOut
from ..services import employees as svc
from ..security import get_caller, require_roles, ensure_owner_or_hr

router = APIRouter(prefix="/employees", tags=["employees"])


@router.get("", response_model=Page[EmployeeListItem], summary="List and search employees")
def list_employees(
    q: str | None = Query(None, min_length=2, max_length=60, description="Search in name, e-mail or employee id"),
    department_id: str | None = Query(None, max_length=10),
    employment_status: str | None = Query(None, max_length=20),
    include_exited: bool = Query(False, description="Also show people who have left (exit_date is set)"),
    page_size: int = Query(20, ge=1, le=100),
    page: int = Query(1, ge=1),
    db: Session = Depends(get_db),
    caller=Depends(require_roles("HR", "ADMIN")),
):

    stmt = select(Employee)
    if q:
        stmt = stmt.where(
            Employee.full_name.icontains(q, autoescape=True)
            | Employee.work_email.icontains(q, autoescape=True)
            | Employee.employee_id.icontains(q, autoescape=True)
        )
    if department_id:
        stmt = stmt.where(Employee.department_id == department_id)
    if employment_status:
        stmt = stmt.where(Employee.employment_status == employment_status)
    if not include_exited:
        stmt = stmt.where(Employee.exit_date.is_(None))

    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(stmt.order_by(Employee.employee_id).limit(page_size).offset((page - 1) * page_size)).all()
    return Page[EmployeeListItem](items=items, total=total, page=page, page_size=page_size, pages=-(-total // page_size))

@router.get("/{employee_id}", response_model=EmployeeDetail, summary="Get one employee")
def get_employee(
    employee_id: str,
    db: Session = Depends(get_db),
    caller=Depends(get_caller),
):
    ensure_owner_or_hr(caller, employee_id)
    return svc.get_employee_or_404(db, employee_id)

@router.post("", response_model=EmployeeDetail, status_code=201, summary="Create an employee")
def create_employee(
    body: EmployeeCreate,
    db: Session = Depends(get_db),
    caller=Depends(require_roles("HR", "ADMIN")),
):
    role = svc.check_org_refs(db, body.department_id, body.role_id, body.manager_id)
    emp = Employee(
        employee_id=svc.next_employee_id(db),
        full_name=f"{body.first_name} {body.last_name}",
        employment_status="Active",
        created_at=date.today(),
        **body.model_dump(),
    )
    db.add(emp)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise BusinessRuleError(f"work_email {body.work_email} is already used", 409)
    svc.start_assignment(db, emp, role, body.hire_date, "Joining")
    db.commit()
    return emp


@router.patch("/{employee_id}", response_model=EmployeeDetail, summary="Change some fields of an employee")
def update_employee(
    employee_id: str,
    body: EmployeeUpdate,
    db: Session = Depends(get_db),
    caller=Depends(require_roles("HR", "ADMIN")),
):
    emp = svc.get_employee_or_404(db, employee_id)
    if emp.exit_date is not None:
        raise BusinessRuleError("This employee has left; their record is closed", 409)
    changes = body.model_dump(exclude_unset=True)

    old_dept = emp.department_id
    new_dept = changes.get("department_id", emp.department_id)
    new_role = changes.get("role_id", emp.role_id)
    new_manager = changes["manager_id"] if "manager_id" in changes else emp.manager_id
    org_changed = (new_dept, new_role, new_manager) != (emp.department_id, emp.role_id, emp.manager_id)
    if org_changed:
        role = svc.check_org_refs(db, new_dept, new_role, new_manager, employee_id=employee_id)

    for field, value in changes.items():
        setattr(emp, field, value)
    if "first_name" in changes or "last_name" in changes:
        emp.full_name = f"{emp.first_name} {emp.last_name}"

    if org_changed:  # keep the assignment HISTORY correct
        reason = "Transfer" if new_dept != old_dept else ("Promotion" if "role_id" in changes else "Manager Change")
        svc.start_assignment(db, emp, role, date.today(), reason)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise BusinessRuleError("That work_email is already used", 409)
    return emp


@router.delete("/{employee_id}", response_model=EmployeeDetail, summary="Soft delete: set exit_date, keep the row")
def exit_employee(
    employee_id: str,
    exit_date: date | None = Query(None, description="Default: today"),
    db: Session = Depends(get_db),
    caller=Depends(require_roles("HR", "ADMIN")),
):
    """Payroll and the ledger need history, so nobody is ever removed from the table. We only set exit_date."""
    emp = svc.get_employee_or_404(db, employee_id)
    if emp.exit_date is not None:
        raise BusinessRuleError("This employee has already left", 409)
    when = exit_date or date.today()
    if when < emp.hire_date:
        raise BusinessRuleError("exit_date cannot be before the hire date")
    emp.exit_date = when
    if emp.employment_status == "Active":
        emp.employment_status = "Terminated"
    svc.close_open_records(db, employee_id, when)
    db.commit()
    return emp


@router.get("/{employee_id}/team", response_model=TeamOut, summary="Direct reports of a manager")
def get_team(
    employee_id: str,
    include_exited: bool = Query(False),
    db: Session = Depends(get_db),
    caller=Depends(require_roles("HR", "ADMIN")),
):
    """Decision: people who left are NOT part of a manager's team by default (nobody manages them any more),
    but include_exited=true shows them, because HR and audits sometimes need the full history."""
    svc.get_employee_or_404(db, employee_id)
    stmt = select(Employee).where(Employee.manager_id == employee_id)
    if not include_exited:
        stmt = stmt.where(Employee.exit_date.is_(None))
    members = db.scalars(stmt.order_by(Employee.employee_id)).all()
    return TeamOut(manager_id=employee_id, include_exited=include_exited, team_size=len(members), members=members)