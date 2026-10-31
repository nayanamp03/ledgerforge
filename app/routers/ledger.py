"""Ledger endpoints (Task 9 / LF-09). There is deliberately NO edit and NO delete for journal entries."""
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..errors import not_found
from ..models import ChartAccount, JournalEntry, JournalLine
from ..schemas import (
    AccountOut, BalanceOut, JournalEntryIn, JournalEntryOut, JournalEntryHead, JournalLineOut, Page, ReversalIn, TrialBalanceOut,
)
from ..services import ledger as svc

router = APIRouter(tags=["ledger"])


def _entry_out(db: Session, entry: JournalEntry) -> JournalEntryOut:
    head = JournalEntryHead.model_validate(entry).model_dump()
    return JournalEntryOut(**head, lines=[JournalLineOut.model_validate(l) for l in svc.lines_of(db, entry.entry_id)])


@router.get("/accounts", response_model=list[AccountOut], summary="Chart of accounts")
def list_accounts(
    account_type: str | None = Query(None, description="ASSET, LIABILITY, EQUITY, INCOME or EXPENSE"),
    postable_only: bool = Query(False, description="Hide the group headings"),
    db: Session = Depends(get_db),
):
    stmt = select(ChartAccount).order_by(ChartAccount.account_code)
    if account_type:
        stmt = stmt.where(ChartAccount.account_type == account_type.upper())
    if postable_only:
        stmt = stmt.where(ChartAccount.is_group == "N")
    return db.scalars(stmt).all()


@router.get("/accounts/{account_code}/balance", response_model=BalanceOut, summary="Balance of an account on a date")
def get_balance(account_code: int, on: date | None = Query(None, description="Count entries dated on or before this day"), db: Session = Depends(get_db)):
    return svc.account_balance(db, account_code, on)


@router.get("/ledger/trial-balance", response_model=TrialBalanceOut, summary="Trial balance and the accounting equation")
def get_trial_balance(on: date | None = Query(None), db: Session = Depends(get_db)):
    return svc.trial_balance(db, on)


@router.post("/journal-entries", response_model=JournalEntryOut, status_code=201, summary="Post a manual journal (refused if debits and credits differ)")
def post_manual_entry(body: JournalEntryIn, db: Session = Depends(get_db)):
    try:
        lines = [svc.LineIn(l.account_code, l.debit, l.credit, l.cost_center_department_id, l.description) for l in body.lines]
        entry = svc.create_journal_entry(
            db, lines, body.entry_date, body.description, "MANUAL", svc.next_manual_source_id(db), body.created_by
        )
        db.commit()
    except Exception:
        db.rollback()  # all or nothing
        raise
    return _entry_out(db, entry)


@router.get("/journal-entries", response_model=Page[JournalEntryHead], summary="List journal entries")
def list_entries(
    source_type: str | None = Query(None),
    posting_period: str | None = Query(None, description="YYYY-MM"),
    account_code: int | None = Query(None, description="Only entries that touch this account"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    stmt = select(JournalEntry)
    if source_type:
        stmt = stmt.where(JournalEntry.source_type == source_type.upper())
    if posting_period:
        stmt = stmt.where(JournalEntry.posting_period == posting_period)
    if account_code is not None:
        stmt = stmt.where(JournalEntry.entry_id.in_(select(JournalLine.entry_id).where(JournalLine.account_code == account_code)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(stmt.order_by(JournalEntry.entry_id).limit(page_size).offset((page - 1) * page_size)).all()
    return Page[JournalEntryHead](items=items, total=total, page=page, page_size=page_size, pages=-(-total // page_size))


@router.get("/journal-entries/{entry_id}", response_model=JournalEntryOut, summary="One entry with all its lines")
def get_entry(entry_id: str, db: Session = Depends(get_db)):
    entry = db.get(JournalEntry, entry_id)
    if entry is None:
        raise not_found("Journal entry")
    return _entry_out(db, entry)


@router.post("/journal-entries/{entry_id}/reverse", response_model=JournalEntryOut, status_code=201, summary="Correct a posted entry by posting its mirror image")
def reverse_entry(entry_id: str, body: ReversalIn, db: Session = Depends(get_db)):
    try:
        entry = svc.reverse_journal_entry(db, entry_id, body.created_by, body.reason, body.entry_date)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return _entry_out(db, entry)
