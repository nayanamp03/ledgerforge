"""Salary logic (Task 5 / LF-05). Pure rules first, database functions after.

Rules the whole module follows
  * Money is Decimal, never float.
  * A pay record is valid on day D when  effective_from <= D  and  (effective_to is NULL or D <= effective_to).
    effective_to is INCLUSIVE and always equals (next effective_from - 1 day).
  * History is never overwritten. A raise CLOSES the old rows and OPENS new ones.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..errors import BusinessRuleError, not_found
from ..models import Employee, Role, SalaryComponent, SalaryRevision, SalaryStructure

LARGE_RAISE_PCT = Decimal("20")  # level-up: raises above this are flagged for a second look
ALLOWED_REASONS = {"Joining", "Annual Increment", "Promotion", "Market Correction"}
FIXED_COMPONENTS = ["BASIC", "HRA", "CONV", "MED", "SPECIAL"]
ONE_RUPEE = Decimal(1)


# ---------------------------------------------------------------- pure rules (no database)
def _r(x: Decimal) -> Decimal:
    """Round to whole rupees. Half-EVEN reproduces the official dataset exactly (checked on all 2,459 revisions)."""
    return x.quantize(ONE_RUPEE, rounding=ROUND_HALF_EVEN)


def split_monthly(annual_fixed: Decimal) -> dict[str, Decimal]:
    """Annual fixed pay -> monthly components, using the rules in salary_components.calculation_rule.

    BASIC   40% of monthly gross          HRA   50% of basic
    CONV    1,600 (800 if gross < 20,000) MED   1,250 (nil if gross < 20,000)
    SPECIAL balancing figure so the parts add up to the gross exactly.
    """
    gross = _r(Decimal(annual_fixed) / 12)
    basic = _r(gross * Decimal("0.4"))
    hra = _r(basic * Decimal("0.5"))
    low_pay = gross < 20000
    conv = Decimal(800) if low_pay else Decimal(1600)
    med = Decimal(0) if low_pay else Decimal(1250)
    special = gross - basic - hra - conv - med
    if special < 0:
        raise BusinessRuleError("Annual fixed pay is too low to cover the fixed allowances")
    return {"BASIC": basic, "HRA": hra, "CONV": conv, "MED": med, "SPECIAL": special}


def pct_change(previous: Decimal, new: Decimal) -> Decimal:
    return ((Decimal(new) - Decimal(previous)) / Decimal(previous) * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def is_valid_on(effective_from: date, effective_to: date | None, on: date) -> bool:
    return effective_from <= on and (effective_to is None or on <= effective_to)


# ---------------------------------------------------------------- reads
@dataclass
class Structure:
    employee_id: str
    on: date
    revision_id: str
    effective_from: date
    effective_to: date | None
    components: list[SalaryStructure]

    @property
    def monthly_gross(self) -> Decimal:
        return sum((c.monthly_amount for c in self.components if c.component_type == "EARNING"), Decimal(0))


def _employee_or_404(db: Session, employee_id: str) -> Employee:
    emp = db.get(Employee, employee_id)
    if not emp:
        raise not_found(f"Employee {employee_id}")
    return emp


def get_structure(db: Session, employee_id: str, on: date) -> Structure:
    """The pay components that were valid for this employee on this date."""
    _employee_or_404(db, employee_id)
    rows = db.scalars(
        select(SalaryStructure)
        .where(
            SalaryStructure.employee_id == employee_id,
            SalaryStructure.effective_from <= on,
            (SalaryStructure.effective_to.is_(None)) | (SalaryStructure.effective_to >= on),
        )
        .order_by(SalaryStructure.structure_id)
    ).all()
    if not rows:
        raise not_found(f"Salary structure for {employee_id} on {on.isoformat()}")
    return Structure(employee_id, on, rows[0].revision_id, rows[0].effective_from, rows[0].effective_to, list(rows))


def list_revisions(db: Session, employee_id: str) -> list[SalaryRevision]:
    _employee_or_404(db, employee_id)
    return list(
        db.scalars(
            select(SalaryRevision).where(SalaryRevision.employee_id == employee_id).order_by(SalaryRevision.effective_from)
        )
    )


# ---------------------------------------------------------------- write
def _next_id(db: Session, column, prefix: str, width: int) -> int:
    top = db.scalar(select(func.max(column)))
    return int(top.split("-")[1]) + 1 if top else 1


def revise_salary(
    db: Session,
    employee_id: str,
    effective_from: date,
    new_annual_fixed: Decimal,
    reason: str,
    approved_by: str | None,
    role_id_after: str | None = None,
) -> tuple[SalaryRevision, list[SalaryStructure]]:
    """Record a pay change: close the current rows, open new ones. Does NOT commit (the caller does)."""
    emp = _employee_or_404(db, employee_id)
    new_annual_fixed = Decimal(new_annual_fixed)
    if reason not in ALLOWED_REASONS:
        raise BusinessRuleError(f"reason must be one of {sorted(ALLOWED_REASONS)}")
    if new_annual_fixed <= 0:
        raise BusinessRuleError("new_annual_fixed must be greater than zero")
    if emp.exit_date and effective_from > emp.exit_date:
        raise BusinessRuleError("Cannot revise pay after the employee's exit date", 409)

    history = list_revisions(db, employee_id)
    last = history[-1] if history else None

    if last is None:  # very first pay record of a new joiner
        if reason != "Joining":
            raise BusinessRuleError("The first pay record of an employee must have reason 'Joining'", 409)
        if effective_from < emp.hire_date:
            raise BusinessRuleError("Joining pay cannot start before the hire date", 409)
        previous, pct = None, None
    else:
        if reason == "Joining":
            raise BusinessRuleError("This employee already has a Joining record", 409)
        if effective_from <= last.effective_from:
            raise BusinessRuleError(
                f"effective_from must be after the latest revision ({last.effective_from.isoformat()}); history is never rewritten",
                409,
            )
        if new_annual_fixed == last.new_annual_fixed:
            raise BusinessRuleError("New pay is the same as the current pay", 422)
        previous, pct = last.new_annual_fixed, pct_change(last.new_annual_fixed, new_annual_fixed)

    role_after = role_id_after or (last.role_id_after if last else None) or emp.role_id
    if db.get(Role, role_after) is None:
        raise BusinessRuleError(f"Unknown role_id {role_after}")

    parts = split_monthly(new_annual_fixed)  # raises if pay is too low

    # 1) close whatever is currently open, the day BEFORE the new pay starts (no gap, no overlap)
    open_rows = db.scalars(
        select(SalaryStructure).where(SalaryStructure.employee_id == employee_id, SalaryStructure.effective_to.is_(None))
    ).all()
    for row in open_rows:
        row.effective_to = effective_from - timedelta(days=1)

    # 2) the revision record
    rev = SalaryRevision(
        revision_id=f"SR-{_next_id(db, SalaryRevision.revision_id, 'SR', 5):05d}",
        employee_id=employee_id,
        effective_from=effective_from,
        revision_reason=reason,
        previous_annual_fixed=previous,
        new_annual_fixed=new_annual_fixed,
        pct_change=pct,
        role_id_after=role_after,
        approved_by=approved_by,
        created_at=date.today(),
    )
    db.add(rev)
    db.flush()

    # 3) open the new component rows
    names = {c.component_id: c for c in db.scalars(select(SalaryComponent).where(SalaryComponent.component_id.in_(FIXED_COMPONENTS)))}
    start = _next_id(db, SalaryStructure.structure_id, "SS", 6)
    new_rows = []
    for i, comp_id in enumerate(FIXED_COMPONENTS):
        meta = names.get(comp_id)
        new_rows.append(
            SalaryStructure(
                structure_id=f"SS-{start + i:06d}",
                employee_id=employee_id,
                component_id=comp_id,
                component_name=meta.component_name if meta else comp_id,
                component_type=meta.component_type if meta else "EARNING",
                monthly_amount=parts[comp_id],
                effective_from=effective_from,
                effective_to=None,
                revision_id=rev.revision_id,
            )
        )
    db.add_all(new_rows)
    db.flush()
    return rev, new_rows


# ---------------------------------------------------------------- audit helper (used by the seeder and the tests)
def find_salary_date_problems(db: Session) -> list[str]:
    """Return a message for every employee whose pay periods have a gap or an overlap. Empty list = healthy."""
    rows = db.execute(
        select(SalaryStructure.employee_id, SalaryStructure.revision_id, SalaryStructure.effective_from, SalaryStructure.effective_to)
        .distinct()
        .order_by(SalaryStructure.employee_id, SalaryStructure.effective_from)
    ).all()
    df = pd.DataFrame(rows, columns=["employee_id", "revision_id", "effective_from", "effective_to"])
    problems = []
    for emp_id, g in df.groupby("employee_id"):
        g = g.reset_index(drop=True)
        for i in range(len(g) - 1):
            this_to, next_from = g.loc[i, "effective_to"], g.loc[i + 1, "effective_from"]
            if pd.isna(this_to):
                problems.append(f"{emp_id}: period {g.loc[i, 'revision_id']} is still open but a later period exists")
            elif this_to + timedelta(days=1) != next_from:
                problems.append(f"{emp_id}: gap or overlap between {g.loc[i, 'revision_id']} and {g.loc[i + 1, 'revision_id']}")
    return problems
