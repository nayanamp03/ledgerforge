"""Payslip endpoints (Task 8 / LF-08). Only the owner or HR may read a payslip (stand-in roles, see app/security.py)."""
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..database import get_db
from ..schemas import PayslipOut
from ..security import Caller, ensure_owner_or_hr, get_caller
from ..services import payslip as svc

router = APIRouter(prefix="/payslips", tags=["payslips"])


@router.get("/{employee_id}/{run_id}", response_model=PayslipOut, summary="Payslip as data (figures come from the payroll engine)")
def payslip_data(employee_id: str, run_id: str, caller: Caller = Depends(get_caller), db: Session = Depends(get_db)):
    ensure_owner_or_hr(caller, employee_id)  # check ownership BEFORE touching any pay figures
    return svc.build_payslip(db, employee_id, run_id)


@router.get("/{employee_id}/{run_id}/pdf", summary="Payslip as a PDF", response_class=Response,
            responses={200: {"content": {"application/pdf": {}}}})
def payslip_pdf(employee_id: str, run_id: str, caller: Caller = Depends(get_caller), db: Session = Depends(get_db)):
    ensure_owner_or_hr(caller, employee_id)
    data = svc.build_payslip(db, employee_id, run_id)
    pdf = svc.render_pdf(data)
    name = f"payslip_{employee_id}_{run_id}.pdf"
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})
