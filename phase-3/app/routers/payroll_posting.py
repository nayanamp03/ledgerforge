"""Post payroll to the ledger and check that payroll and the books agree (Task 9). HR only (header stand-in until Task 13)."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..schemas import JournalEntryOut, JournalLineOut
from ..security import Caller, require_hr
from ..services import ledger
from ..services import payroll_posting as svc

router = APIRouter(prefix="/payroll", tags=["payroll to ledger"])


class PostRunIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    created_by: str = Field(min_length=1, max_length=10, description="User id posting the run, for example U-0099")


@router.post("/runs/{run_id}/post", response_model=JournalEntryOut, status_code=201, summary="Post a payroll run to the ledger (HR only)")
def post_run(run_id: str, body: PostRunIn, db: Session = Depends(get_db), _caller: Caller = Depends(require_hr)):
    try:
        entry = svc.post_payroll_run(db, run_id, body.created_by)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return JournalEntryOut(
    **{
        key: getattr(entry, key)
        for key in (
            "entry_id",
            "entry_date",
            "posting_period",
            "financial_year",
            "description",
            "source_type",
            "source_id",
            "status",
            "total_debit",
            "total_credit",
            "reverses_entry_id",
        )
    },
    lines=[
        JournalLineOut.model_validate(line)
        for line in ledger.lines_of(db, entry.entry_id)
    ],
)

@router.get("/ledger-reconciliation", summary="Check 2: payroll totals against the ledger, month by month (HR only)")
def reconciliation(db: Session = Depends(get_db), _caller: Caller = Depends(require_hr)):
    return svc.reconcile_payroll(db)
