"""Salary endpoints (Task 5 / LF-05)."""
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..schemas import ComponentOut, RevisionCreated, RevisionIn, RevisionOut, StructureOut
from ..services import salary as svc
from ..security import get_caller, require_roles, ensure_owner_or_hr

router = APIRouter(prefix="/employees/{employee_id}/salary", tags=["salary"])


def _structure_out(s: svc.Structure) -> StructureOut:
    gross = s.monthly_gross
    return StructureOut(
        employee_id=s.employee_id,
        on=s.on,
        revision_id=s.revision_id,
        effective_from=s.effective_from,
        effective_to=s.effective_to,
        monthly_gross=gross,
        components=[ComponentOut.model_validate(c) for c in s.components],
    )


def _revision_out(r) -> RevisionOut:
    out = RevisionOut.model_validate(r)
    out.large_raise = r.pct_change is not None and r.pct_change > svc.LARGE_RAISE_PCT
    return out


@router.get("", response_model=StructureOut, summary="Pay components valid on a date")
def get_salary(
    employee_id: str,
    on: date | None = Query(None, description="Default: today. Example: 2025-12-31"),
    db: Session = Depends(get_db),
    caller=Depends(get_caller),
):
    ensure_owner_or_hr(caller, employee_id)
    return _structure_out(svc.get_structure(db, employee_id, on or date.today()))


@router.get("/revisions", response_model=list[RevisionOut], summary="Every pay change, oldest first")
def get_revisions(
    employee_id: str,
    db: Session = Depends(get_db),
    caller=Depends(get_caller),
):
    ensure_owner_or_hr(caller, employee_id)
    return [_revision_out(r) for r in svc.list_revisions(db, employee_id)]
    


@router.post("/revisions", response_model=RevisionCreated, status_code=201, summary="Record a raise (closes old rows, opens new ones)")
def create_revision(
    employee_id: str,
    body: RevisionIn,
    db: Session = Depends(get_db),
    caller=Depends(require_roles("HR", "ADMIN")),
):
    try:
        rev, _rows = svc.revise_salary(
            db, employee_id, body.effective_from, body.new_annual_fixed, body.reason, body.approved_by, body.role_id_after
        )
        db.commit()
    except Exception:
        db.rollback()  # all or nothing: a failed revision leaves the old pay untouched
        raise
    return RevisionCreated(revision=_revision_out(rev), structure=_structure_out(svc.get_structure(db, employee_id, body.effective_from)))
