"""The three core financial reports (Task 15 / LF-15). Finance team only: ACCOUNTANT and ADMIN."""
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from ..database import get_db
from ..security import require_finance
from ..services import financial_reports as svc

router = APIRouter(prefix="/reports", tags=["financial reports"], dependencies=[Depends(require_finance)])


@router.get("/trial-balance", summary="Trial balance for a date range (JSON, or CSV for verify_ledgerforge.py with ?format=csv)")
def trial_balance(from_date: date | None = None, to_date: date | None = None, format: Literal["json", "csv"] = Query("json"),
                  db: Session = Depends(get_db)):
    report = svc.trial_balance(db, from_date, to_date)
    if format == "csv":
        return PlainTextResponse(svc.trial_balance_csv(report), media_type="text/csv",
                                 headers={"Content-Disposition": 'attachment; filename="my_trial_balance.csv"'})
    return report


@router.get("/profit-and-loss", summary="Income, expenses and net profit for a date range, with group totals")
def profit_and_loss(from_date: date | None = None, to_date: date | None = None, db: Session = Depends(get_db)):
    return svc.profit_and_loss(db, from_date, to_date)


@router.get("/balance-sheet", summary="Assets, liabilities and equity on a date; assets = liabilities + equity + profit")
def balance_sheet(as_of: date | None = None, db: Session = Depends(get_db)):
    return svc.balance_sheet(db, as_of)
