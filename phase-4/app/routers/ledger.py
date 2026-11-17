from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..errors import BusinessRuleError
from ..models import Account, JournalEntry
from ..schemas import (AccountBalanceOut, AccountOut, JournalEntryIn, JournalEntryListItem, JournalEntryOut, Page, PayrollPostingOut, ReverseIn,
                       TrialBalanceOut)
from ..security import Caller, require_finance
from ..services import ledger as svc
from ..services import payroll_posting as payroll_svc
from ..pagination import PageParams, page_params, paginate_list, paginate_select
from fastapi import Response

router = APIRouter(prefix="/ledger", tags=["ledger"], dependencies=[Depends(require_finance)])
EDIT_REFUSAL = "Posted entries cannot be edited or deleted. Post a reversal with POST /ledger/entries/{entry_id}/reverse, then post the correct entry."


def entry_out(db: Session, entry: JournalEntry) -> JournalEntryOut:
    out = JournalEntryOut.model_validate(entry)
    out.lines = [l for l in svc.entry_lines(db, entry.entry_id)]
    return out


def who(caller: Caller) -> str:
    return caller.employee_id or caller.role


@router.get("/accounts", response_model=list[AccountOut], summary="The chart of accounts")
def list_accounts(response: Response, p: PageParams = Depends(page_params), db: Session = Depends(get_db)):
    return paginate_select(db, select(Account).order_by(Account.account_code), p, response)


@router.get("/accounts/{account_code}/balance", response_model=AccountBalanceOut, summary="Balance of an account on a date")
def balance(account_code: str, as_of: date | None = Query(None, description="Default: everything posted so far"), db: Session = Depends(get_db)):
    return svc.account_balance(db, account_code, as_of)


@router.get("/trial-balance", response_model=TrialBalanceOut, summary="Every account's debits and credits, and the accounting equation")
def trial_balance(as_of: date | None = Query(None), db: Session = Depends(get_db)):
    return svc.trial_balance(db, as_of)


@router.get("/entries", response_model=Page[JournalEntryListItem], summary="List journal entries")
def list_entries(source_type: str | None = Query(None, max_length=30), from_date: date | None = None, to_date: date | None = None,
                 page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    stmt = select(JournalEntry)
    if source_type:
        stmt = stmt.where(JournalEntry.source_type == source_type)
    if from_date:
        stmt = stmt.where(JournalEntry.entry_date >= from_date)
    if to_date:
        stmt = stmt.where(JournalEntry.entry_date <= to_date)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(stmt.order_by(JournalEntry.entry_id).limit(page_size).offset((page - 1) * page_size)).all()
    return Page[JournalEntryListItem](items=items, total=total, page=page, page_size=page_size, pages=-(-total // page_size))


@router.get("/entries/{entry_id}", response_model=JournalEntryOut, summary="One entry with its lines")
def get_entry(entry_id: str, db: Session = Depends(get_db)):
    return entry_out(db, svc.get_entry(db, entry_id))


@router.post("/entries", response_model=JournalEntryOut, status_code=201, summary="Post a manual entry (refused unless debits equal credits)")
def post_entry(body: JournalEntryIn, caller: Caller = Depends(require_finance), db: Session = Depends(get_db)):
    try:
        entry = svc.create_journal_entry(
            db, entry_date=body.entry_date, description=body.description, created_by=who(caller),
            lines=[svc.Line(l.account_code, l.debit, l.credit, l.cost_center, l.description) for l in body.lines],
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return entry_out(db, entry)


@router.patch("/entries/{entry_id}", summary="Refused: posted entries are read-only")
def refuse_patch(entry_id: str):
    raise BusinessRuleError(EDIT_REFUSAL, 409)


@router.put("/entries/{entry_id}", summary="Refused: posted entries are read-only")
def refuse_put(entry_id: str):
    raise BusinessRuleError(EDIT_REFUSAL, 409)


@router.delete("/entries/{entry_id}", summary="Refused: posted entries are read-only")
def refuse_delete(entry_id: str):
    raise BusinessRuleError(EDIT_REFUSAL, 409)


@router.post("/entries/{entry_id}/reverse", response_model=JournalEntryOut, status_code=201, summary="Correct an entry by posting its mirror image")
def reverse(entry_id: str, body: ReverseIn, caller: Caller = Depends(require_finance), db: Session = Depends(get_db)):
    try:
        original = svc.get_entry(db, entry_id)
        entry = svc.reverse_entry(db, entry_id, entry_date=body.entry_date or original.entry_date, created_by=who(caller), reason=body.reason)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return entry_out(db, entry)


@router.get("/payroll/{run_id}/preview", response_model=PayrollPostingOut, summary="Would the engine's payroll posting equal what the ledger holds?")
def payroll_preview(run_id: str, db: Session = Depends(get_db)):
    payroll_svc.get_run(db, run_id)
    return payroll_svc.compare_with_posted(db, run_id)


@router.post("/payroll/{run_id}/post", response_model=JournalEntryOut, status_code=201, summary="Post a payroll run from the engine's figures (once only)")
def payroll_post(run_id: str, caller: Caller = Depends(require_finance), db: Session = Depends(get_db)):
    try:
        entry = payroll_svc.post_payroll_run(db, run_id, who(caller))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return entry_out(db, entry)
