from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..errors import BusinessRuleError
from ..models import PayrollRun
from ..security import Caller, require_finance, require_hr
from ..services import payroll_workflow as svc

router = APIRouter(tags=["payroll-workflow"])


def committed(db: Session, work):
    try:
        result = work()
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


@router.post("/payroll/runs/{run_id}/process")
def process_payroll(
    run_id: str,
    caller: Caller = Depends(require_hr),
    db: Session = Depends(get_db),
):
    return committed(db, lambda: svc.process_run(db, run_id))


@router.post("/payroll/runs/{run_id}/approve")
def approve_payroll(
    run_id: str,
    caller: Caller = Depends(require_hr),
    db: Session = Depends(get_db),
):
    return committed(
        db,
        lambda: svc.approve_run(
            db, run_id, approved_by=caller.employee_id or caller.role
        )[0],
    )


@router.post("/payroll/runs/{run_id}/pay")
def pay_payroll(
    run_id: str,
    paid_date: date,
    caller: Caller = Depends(require_finance),
    db: Session = Depends(get_db),
):
    return committed(db, lambda: svc.pay_run(db, run_id, paid_date=paid_date))


@router.post("/payroll/runs/{run_id}/reverse")
def reverse_payroll(
    run_id: str,
    reason: str,
    reversal_date: date,
    caller: Caller = Depends(require_finance),
    db: Session = Depends(get_db),
):
    return committed(
        db,
        lambda: svc.reverse_payroll_run(
            db,
            run_id,
            reversed_by=caller.employee_id or caller.role,
            reversal_date=reversal_date,
            reason=reason,
        )[0],
    )
