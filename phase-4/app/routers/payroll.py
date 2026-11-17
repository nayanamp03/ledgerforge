from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import PayrollRun
from ..schemas import PayrollResultOut, PayrollRunListItem, PayrollRunSummaryOut
from ..security import require_hr
from ..services import payroll_run as svc
from ..pagination import PageParams, page_params, paginate_list, paginate_select
from fastapi import Response

router = APIRouter(prefix="/payroll", tags=["payroll"], dependencies=[Depends(require_hr)])


def result_out(run_id: str, r) -> PayrollResultOut:
    data = {f: getattr(r, f) for f in PayrollResultOut.model_fields if f not in ("run_id", "explanation")}
    return PayrollResultOut(run_id=run_id, explanation=list(r.steps), **data)


@router.get("/runs", response_model=list[PayrollRunListItem], summary="List the monthly payroll runs")
def list_runs(response: Response, p: PageParams = Depends(page_params), db: Session = Depends(get_db)):
    return paginate_select(db, select(PayrollRun).order_by(PayrollRun.run_id), p, response)


@router.get("/runs/{run_id}/summary", response_model=PayrollRunSummaryOut, summary="Engine totals for a run next to the official totals")
def run_summary(run_id: str, db: Session = Depends(get_db)):
    run = svc.get_run(db, run_id)
    results = [r for _role, r in svc.calculate_run(db, run_id)]
    gross = sum((r.gross_pay for r in results), Decimal(0))
    ded = sum((r.total_deductions for r in results), Decimal(0))
    net = sum((r.net_pay for r in results), Decimal(0))
    cost = sum((r.employer_cost for r in results), Decimal(0))
    return PayrollRunSummaryOut(
        run_id=run_id, employees=len(results), official_employees=run.employees_paid,
        gross_pay=gross, official_gross_pay=run.total_gross, total_deductions=ded, official_total_deductions=run.total_deductions,
        net_pay=net, official_net_pay=run.total_net, employer_cost=cost, official_employer_cost=run.total_employer_cost,
        matches_official=(len(results) == run.employees_paid and gross == run.total_gross and ded == run.total_deductions
                          and net == run.total_net and cost == run.total_employer_cost),
    )


@router.get("/{employee_id}/{run_id}", response_model=PayrollResultOut, summary="Pay of one employee for one month, with the explanation")
def employee_month(employee_id: str, run_id: str, db: Session = Depends(get_db)):
    _role, result = svc.calculate_one(db, employee_id, run_id)
    return result_out(run_id, result)
