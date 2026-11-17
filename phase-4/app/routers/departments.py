from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Department, Employee, EmployeeAssignment
from ..schemas import DepartmentOut, MemberOut
from ..security import require_roles
from ..pagination import PageParams, page_params, paginate_list, paginate_select
from fastapi import Response

router = APIRouter(
    prefix="/departments",
    tags=["departments"],
    dependencies=[Depends(require_roles("HR", "ACCOUNTANT", "ADMIN"))],
)

@router.get("", response_model=list[DepartmentOut])
def list_departments(response: Response, p: PageParams = Depends(page_params), db: Session = Depends(get_db)):
    return paginate_select(db, select(Department).order_by(Department.department_id), p, response)


@router.get("/{department_id}", response_model=DepartmentOut)
def get_department(department_id: str, db: Session = Depends(get_db)):
    d = db.get(Department, department_id)
    if not d:
        raise HTTPException(404, "Department not found")
    return d


@router.get("/{department_id}/members", response_model=list[MemberOut], summary="Who was in this department on a date?")
def department_members(
    department_id: str,
    on: date | None = Query(None, description="Default: today. Example: 2025-06-30"),
    db: Session = Depends(get_db),
):
    """Uses the assignment HISTORY (not the employees table, which only knows today)."""
    if not db.get(Department, department_id):
        raise HTTPException(404, "Department not found")
    on = on or date.today()
    rows = db.execute(
        select(Employee.employee_id, Employee.full_name, EmployeeAssignment.role_id, EmployeeAssignment.effective_from, EmployeeAssignment.effective_to)
        .join(EmployeeAssignment, EmployeeAssignment.employee_id == Employee.employee_id)
        .where(
            EmployeeAssignment.department_id == department_id,
            EmployeeAssignment.effective_from <= on,
            (EmployeeAssignment.effective_to.is_(None)) | (EmployeeAssignment.effective_to >= on),
        )
        .order_by(Employee.employee_id)
    ).all()
    return [MemberOut(employee_id=r[0], full_name=r[1], role_id=r[2], assigned_from=r[3], assigned_to=r[4]) for r in rows]
