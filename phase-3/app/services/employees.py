"""Employee rules (Task 4 / LF-04): validation helpers and history bookkeeping."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..errors import BusinessRuleError, not_found
from ..models import Department, Employee, EmployeeAssignment, Role, SalaryStructure


def get_employee_or_404(db: Session, employee_id: str) -> Employee:
    emp = db.get(Employee, employee_id)
    if not emp:
        raise not_found(f"Employee {employee_id}")
    return emp


def check_org_refs(db: Session, department_id: str, role_id: str, manager_id: str | None, employee_id: str | None = None) -> Role:
    """Department, role and manager must exist and fit together."""
    if db.get(Department, department_id) is None:
        raise BusinessRuleError(f"Unknown department_id {department_id}")
    role = db.get(Role, role_id)
    if role is None:
        raise BusinessRuleError(f"Unknown role_id {role_id}")
    if role.department_id != department_id:
        raise BusinessRuleError(f"Role {role_id} belongs to department {role.department_id}, not {department_id}")
    if manager_id is not None:
        if manager_id == employee_id:
            raise BusinessRuleError("An employee cannot be their own manager")
        manager = db.get(Employee, manager_id)
        if manager is None:
            raise BusinessRuleError(f"Unknown manager_id {manager_id}")
        if manager.exit_date is not None:
            raise BusinessRuleError(f"Manager {manager_id} has already left the company")
        if employee_id is not None:  # no loops: walk UP from the new manager, we must never meet the employee
            seen, cursor = set(), manager
            while cursor is not None and cursor.employee_id not in seen:
                if cursor.manager_id == employee_id:
                    raise BusinessRuleError("This manager assignment would create a reporting loop")
                seen.add(cursor.employee_id)
                cursor = db.get(Employee, cursor.manager_id) if cursor.manager_id else None
    return role


def next_employee_id(db: Session) -> str:
    top = db.scalar(select(func.max(Employee.employee_id)))
    return f"EMP-{int(top.split('-')[1]) + 1:04d}" if top else "EMP-0001"


def _next_assignment_id(db: Session) -> str:
    top = db.scalar(select(func.max(EmployeeAssignment.assignment_id)))
    return f"AS-{int(top.split('-')[1]) + 1:05d}" if top else "AS-00001"


def open_assignment(db: Session, employee_id: str) -> EmployeeAssignment | None:
    return db.scalar(
        select(EmployeeAssignment).where(EmployeeAssignment.employee_id == employee_id, EmployeeAssignment.effective_to.is_(None))
    )


def start_assignment(db: Session, emp: Employee, role: Role, start: date, reason: str) -> EmployeeAssignment:
    """Close the open assignment (the day before `start`) and open a new one that mirrors the employee row."""
    current = open_assignment(db, emp.employee_id)
    if current is not None:
        if current.effective_from >= start:  # changed twice on the same day: just overwrite today's row
            current.department_id, current.role_id = emp.department_id, emp.role_id
            current.job_level, current.manager_id, current.change_reason = role.level, emp.manager_id, reason
            return current
        current.effective_to = start - timedelta(days=1)
    new = EmployeeAssignment(
        assignment_id=_next_assignment_id(db),
        employee_id=emp.employee_id,
        effective_from=start,
        effective_to=None,
        department_id=emp.department_id,
        role_id=emp.role_id,
        job_level=role.level,
        manager_id=emp.manager_id,
        change_reason=reason,
    )
    db.add(new)
    db.flush()
    return new


def close_open_records(db: Session, employee_id: str, exit_date: date) -> None:
    """When someone leaves, their open assignment and open pay rows end on the exit date (same as the dataset)."""
    current = open_assignment(db, employee_id)
    if current is not None:
        current.effective_to = max(exit_date, current.effective_from)
    for row in db.scalars(
        select(SalaryStructure).where(SalaryStructure.employee_id == employee_id, SalaryStructure.effective_to.is_(None))
    ):
        row.effective_to = max(exit_date, row.effective_from)
