"""Monthly PF, ESI and TDS reports and their reconciliation (Task 14 / LF-14). HR, ACCOUNTANT and ADMIN."""
from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from ..database import get_db
from ..security import require_roles
from ..services import statutory_reports as svc

router = APIRouter(prefix="/reports/statutory", tags=["statutory reports"], dependencies=[Depends(require_roles("ADMIN", "HR", "ACCOUNTANT"))])


@router.get("/reconciliation", summary="Reconcile PF, ESI, TDS and professional tax for EVERY payroll run")
def reconcile_all(db: Session = Depends(get_db)):
    return svc.reconcile_all(db)


@router.get("/{run_id}/reconciliation", summary="Report totals vs payroll sums vs ledger for one run")
def reconcile_one(run_id: str, db: Session = Depends(get_db)):
    return svc.reconcile(db, run_id)


@router.get("/{run_id}/{kind}", summary="Monthly PF, ESI or TDS report (JSON, or CSV with ?format=csv)")
def statutory_report(run_id: str, kind: Literal["pf", "esi", "tds"], format: Literal["json", "csv"] = Query("json"), db: Session = Depends(get_db)):
    report = svc.build(db, kind, run_id)
    if format == "csv":
        return PlainTextResponse(svc.to_csv(report), media_type="text/csv",
                                 headers={"Content-Disposition": f'attachment; filename="{kind}_{run_id}.csv"'})
    return report
