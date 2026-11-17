from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from ..cache import report_cache
from ..database import get_db
from ..security import require_finance
from ..services import financial_reports as svc

def cached(response: Response, work):
    """Runs the report and tells the caller (header X-Cache) whether the expensive part came from the cache."""
    before = report_cache.hits
    result = work()
    response.headers["X-Cache"] = "HIT" if report_cache.hits > before else "MISS"
    return result


router = APIRouter(prefix="/reports", tags=["financial reports"], dependencies=[Depends(require_finance)])


@router.get("/trial-balance", summary="Trial balance for a date range (JSON, or CSV for verify_ledgerforge.py with ?format=csv)")
def trial_balance(response: Response, from_date: date | None = None, to_date: date | None = None,
                  format: Literal["json", "csv"] = Query("json"), db: Session = Depends(get_db)):
    report = cached(response, lambda: svc.trial_balance(db, from_date, to_date))
    if format == "csv":
        return PlainTextResponse(svc.trial_balance_csv(report), media_type="text/csv",
                                 headers={"Content-Disposition": 'attachment; filename="my_trial_balance.csv"'})
    return report


@router.get("/profit-and-loss", summary="Income, expenses and net profit for a date range, with group totals")
def profit_and_loss(response: Response, from_date: date | None = None, to_date: date | None = None, db: Session = Depends(get_db)):
    return cached(response, lambda: svc.profit_and_loss(db, from_date, to_date))


@router.get("/balance-sheet", summary="Assets, liabilities and equity on a date; assets = liabilities + equity + profit")
def balance_sheet(response: Response, as_of: date | None = None, db: Session = Depends(get_db)):
    return cached(response, lambda: svc.balance_sheet(db, as_of))
