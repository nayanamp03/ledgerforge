"""A STAND-IN for login (real JWT login and roles come in Task 13 / LF-13).

The caller says who they are with two headers:
    X-Role:        EMPLOYEE, HR, ACCOUNTANT or ADMIN
    X-Employee-Id: required for EMPLOYEE (the caller's own id, e.g. EMP-0002)

WARNING: this is NOT secure, because the caller simply states who they are. It exists so the ownership rule
("only the owner or HR may fetch a payslip") can be built and tested now. Task 13 replaces it with a signed token.
"""
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException

ROLES = {"EMPLOYEE", "HR", "ACCOUNTANT", "ADMIN"}
PRIVILEGED = {"HR", "ADMIN"}  # may read any payslip
FINANCE = {"ACCOUNTANT", "ADMIN"}  # may read and write the books


@dataclass(frozen=True)
class Caller:
    role: str
    employee_id: str | None = None


def get_caller(
    x_role: str | None = Header(None, description="EMPLOYEE, HR, ACCOUNTANT or ADMIN (stand-in for login)"),
    x_employee_id: str | None = Header(None, description="Your own employee id; required when X-Role is EMPLOYEE"),
) -> Caller:
    if not x_role or x_role.upper() not in ROLES:
        raise HTTPException(401, "Send the X-Role header: EMPLOYEE, HR, ACCOUNTANT or ADMIN (real login arrives in Task 13)")
    role = x_role.upper()
    if role == "EMPLOYEE" and not x_employee_id:
        raise HTTPException(401, "Employees must also send the X-Employee-Id header")
    return Caller(role=role, employee_id=x_employee_id)


def require_hr(caller: Caller = Depends(get_caller)) -> Caller:
    if caller.role not in PRIVILEGED:
        raise HTTPException(403, "Only HR may do this")
    return caller


def require_finance(caller: Caller = Depends(get_caller)) -> Caller:
    """The books are for the accountants (and the admin)."""
    if caller.role not in FINANCE:
        raise HTTPException(403, "Only the finance team may do this")
    return caller


def ensure_owner_or_hr(caller: Caller, employee_id: str) -> None:
    """A payslip may be read by its owner or by HR, nobody else."""
    if caller.role in PRIVILEGED or caller.employee_id == employee_id:
        return
    raise HTTPException(403, "You may only see your own payslip")
