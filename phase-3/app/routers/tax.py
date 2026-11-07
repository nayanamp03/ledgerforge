"""Tax rules as data (Task 14 / LF-14).

Reading the rules and the tax explanation: HR, ACCOUNTANT, ADMIN.
CHANGING a rule: ADMIN only. Every change is dated, validated and written to the audit trail."""
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import TaxRuleAudit
from ..security import Caller, require_roles
from ..services import payroll as engine
from ..services import tax_rules as svc
from ..services.payroll import money
from ..services.payroll_run import financial_year_of, load_rules

router = APIRouter(prefix="/tax", tags=["tax rules"])
require_admin = require_roles("ADMIN")
require_reader = require_roles("ADMIN", "HR", "ACCOUNTANT")


class SlabOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    slab_id: str
    regime: str
    financial_year: str
    income_from: Decimal
    income_to: Decimal | None
    rate_percent: Decimal
    effective_from: date


class SlabChangeIn(BaseModel):
    """Only the fields you send are changed. Send income_to = null to make a slab open-ended."""
    effective_from: date = Field(description="The date the new rule starts. Must be after the last processed payroll period.")
    reason: str = Field(min_length=3, max_length=250)
    rate_percent: Decimal | None = Field(None, ge=0, le=100)
    income_from: Decimal | None = Field(None, ge=0)
    income_to: Decimal | None = Field(None, ge=0)


class ParameterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    parameter: str
    value: Decimal
    effective_from: date


class ParameterChangeIn(BaseModel):
    value: Decimal
    effective_from: date
    reason: str = Field(min_length=3, max_length=250)


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    audit_id: int
    changed_at: str
    changed_by: str
    rule_type: str
    rule_key: str
    effective_from: date
    old_value: str | None
    new_value: str
    reason: str


class BreakdownOut(BaseModel):
    on: date
    financial_year: str
    monthly_fixed_gross: Decimal
    annual_fixed_pay: Decimal
    standard_deduction: Decimal
    annual_taxable_income: Decimal
    slab_tax: Decimal
    rebate: Decimal
    marginal_relief: Decimal
    cess: Decimal
    annual_tax: Decimal
    monthly_tax: Decimal


def committed(db: Session, work):
    try:
        result = work()
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


@router.get("/slabs", response_model=list[SlabOut], summary="The slabs in force on a date")
def list_slabs(financial_year: str = Query(..., pattern=r"^FY\d{4}-\d{2}$"), on: date | None = None, regime: str = "NEW",
               _caller: Caller = Depends(require_reader), db: Session = Depends(get_db)):
    return svc.slabs_in_force(db, financial_year, regime, on)


@router.put("/slabs/{slab_id}", response_model=list[SlabOut], summary="ADMIN: change a slab (creates a dated version)")
def change_slab(slab_id: str, body: SlabChangeIn, caller: Caller = Depends(require_admin), db: Session = Depends(get_db)):
    sent = body.model_fields_set
    change = svc.SlabChange(rate_percent=body.rate_percent, income_from=body.income_from,
                            income_to=body.income_to if "income_to" in sent else svc.UNSET)
    return committed(db, lambda: svc.change_slab(db, slab_id, change, effective_from=body.effective_from, reason=body.reason,
                                                 changed_by=caller.user_id or caller.role))


@router.get("/parameters", response_model=list[ParameterOut], summary="Standard deduction, rebate limit and cess in force on a date")
def list_parameters(on: date | None = None, _caller: Caller = Depends(require_reader), db: Session = Depends(get_db)):
    return svc.parameters_in_force(db, on)


@router.put("/parameters/{parameter}", response_model=ParameterOut, summary="ADMIN: change a tax parameter (creates a dated version)")
def change_parameter(parameter: str, body: ParameterChangeIn, caller: Caller = Depends(require_admin), db: Session = Depends(get_db)):
    return committed(db, lambda: svc.change_parameter(db, parameter, body.value, effective_from=body.effective_from, reason=body.reason,
                                                      changed_by=caller.user_id or caller.role))


@router.get("/audit", response_model=list[AuditOut], summary="ADMIN: who changed which rule, when and why")
def audit(_caller: Caller = Depends(require_admin), db: Session = Depends(get_db)):
    return db.scalars(select(TaxRuleAudit).order_by(TaxRuleAudit.audit_id)).all()


@router.get("/breakdown", response_model=BreakdownOut, summary="Annual tax from a monthly fixed pay, step by step")
def breakdown(monthly_fixed_gross: Decimal = Query(..., gt=0), on: date = Query(...),
              _caller: Caller = Depends(require_reader), db: Session = Depends(get_db)):
    fy = financial_year_of(on)
    _rates, tax = load_rules(db, fy, on)
    taxable = engine.annual_taxable_income(monthly_fixed_gross, tax)
    b = engine.annual_tax_breakdown(taxable, tax)
    return BreakdownOut(on=on, financial_year=fy, monthly_fixed_gross=monthly_fixed_gross, annual_fixed_pay=monthly_fixed_gross * 12,
                        standard_deduction=tax.standard_deduction, annual_taxable_income=money(b.taxable_income), slab_tax=money(b.slab_tax),
                        rebate=money(b.rebate), marginal_relief=money(b.marginal_relief), cess=money(b.cess), annual_tax=money(b.annual_tax),
                        monthly_tax=money(b.monthly_tax))
