"""Task 14: change tax rules safely.

Rules are DATA (tax_slabs, tax_parameters) and they are DATED. A change never edits last year's rule:

* It creates a new version that starts on `effective_from` (or, when a version already starts on that exact date,
  corrects that version and says so in the audit trail).
* A date inside a period that has already been processed or paid is refused, so closed months can never change.
* Every change is written to tax_rule_audit: who, when, old value, new value, reason.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..errors import BusinessRuleError, not_found
from ..models import PayrollRun, TaxParameter, TaxRuleAudit, TaxSlab

HUNDRED = Decimal(100)
PARAMETER_LIMITS = {  # name -> (minimum, maximum or None)
    "standard_deduction": (Decimal(0), None),
    "rebate_threshold_taxable": (Decimal(0), None),
    "health_education_cess_percent": (Decimal(0), HUNDRED),
}
UNSET = object()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def latest_closed_period_end(db: Session) -> date | None:
    """The end of the latest payroll period that is no longer a draft. Rules cannot change on or before it."""
    return db.scalar(select(func.max(PayrollRun.period_end)).where(PayrollRun.status != "DRAFT"))


def ensure_open_period(db: Session, effective_from: date) -> None:
    closed = latest_closed_period_end(db)
    if closed is not None and effective_from <= closed:
        raise BusinessRuleError(
            f"A tax rule cannot take effect on {effective_from}: payroll up to {closed} is already processed or paid. "
            f"Choose a date after {closed}.", 409)


def _describe(s: TaxSlab | dict) -> str:
    g = (lambda k: s[k]) if isinstance(s, dict) else (lambda k: getattr(s, k))
    upper = "no limit" if g("income_to") is None else f"{Decimal(g('income_to')):.2f}"
    return f"{Decimal(g('income_from')):.2f} to {upper} at {Decimal(g('rate_percent')):.2f}%"


def validate_slab_set(rows: list[dict]) -> None:
    """Slabs must start at 0, join end to start, have rates 0-100 and only the last one may be open-ended."""
    rows = sorted(rows, key=lambda r: r["income_from"])
    if not rows:
        raise BusinessRuleError("A slab set cannot be empty")
    if rows[0]["income_from"] != 0:
        raise BusinessRuleError("The first slab must start at 0")
    for i, r in enumerate(rows):
        if not (Decimal(0) <= r["rate_percent"] <= HUNDRED):
            raise BusinessRuleError("A slab rate must be between 0 and 100 percent")
        last = i == len(rows) - 1
        if last:
            if r["income_to"] is not None:
                raise BusinessRuleError("The last slab must have no upper limit")
        else:
            if r["income_to"] is None or r["income_to"] <= r["income_from"]:
                raise BusinessRuleError("Only the last slab may be open-ended, and every slab must end above where it starts")
            if rows[i + 1]["income_from"] != r["income_to"]:
                raise BusinessRuleError(f"Slabs must join with no gap or overlap (a slab ends at {r['income_to']}, the next starts at {rows[i + 1]['income_from']})")


def slab_versions(db: Session, financial_year: str, regime: str = "NEW") -> list[date]:
    return list(db.scalars(
        select(TaxSlab.effective_from).where(TaxSlab.financial_year == financial_year, TaxSlab.regime == regime).distinct().order_by(TaxSlab.effective_from)))


def slabs_in_force(db: Session, financial_year: str, regime: str = "NEW", on: date | None = None) -> list[TaxSlab]:
    stmt = select(func.max(TaxSlab.effective_from)).where(TaxSlab.financial_year == financial_year, TaxSlab.regime == regime)
    if on is not None:
        stmt = stmt.where(TaxSlab.effective_from <= on)
    version = db.scalar(stmt)
    if version is None:
        return []
    return list(db.scalars(select(TaxSlab).where(TaxSlab.financial_year == financial_year, TaxSlab.regime == regime, TaxSlab.effective_from == version)
                           .order_by(TaxSlab.income_from)))


def _next_slab_id(db: Session) -> int:
    ids = [int(i[3:]) for i in db.scalars(select(TaxSlab.slab_id)) if i.startswith("TS-") and i[3:].isdigit()]
    return max(ids, default=0) + 1


@dataclass
class SlabChange:
    rate_percent: Decimal | None = None
    income_from: Decimal | None = None
    income_to: object = UNSET  # None means "no upper limit"; UNSET means "leave as it is"


def change_slab(db: Session, slab_id: str, change: SlabChange, *, effective_from: date, reason: str, changed_by: str) -> list[TaxSlab]:
    """Apply a change to one slab. Returns the slab set that is now in force from `effective_from`."""
    target = db.get(TaxSlab, slab_id)
    if target is None:
        raise not_found(f"Tax slab {slab_id}")
    ensure_open_period(db, effective_from)
    fy_start = int(target.financial_year[2:6])
    if not (date(fy_start, 4, 1) <= effective_from <= date(fy_start + 1, 3, 31)):
        raise BusinessRuleError(f"The date must fall inside {target.financial_year} (1 Apr {fy_start} to 31 Mar {fy_start + 1})", 422)

    # the slab's position inside its own version, then the same position in the version in force on the new date
    own_set = [x.slab_id for x in slabs_in_force(db, target.financial_year, target.regime, target.effective_from)]
    if slab_id not in own_set:  # an id from an older version that a newer one has replaced
        own_set = [x.slab_id for x in db.scalars(select(TaxSlab).where(
            TaxSlab.financial_year == target.financial_year, TaxSlab.regime == target.regime, TaxSlab.effective_from == target.effective_from
        ).order_by(TaxSlab.income_from))]
    position = own_set.index(slab_id)
    base = slabs_in_force(db, target.financial_year, target.regime, effective_from)
    if not base or position >= len(base):
        raise BusinessRuleError(f"No slab set of {target.financial_year} is in force on {effective_from}", 409)

    rows = [{"income_from": s.income_from, "income_to": s.income_to, "rate_percent": s.rate_percent, "note": s.note} for s in base]
    old = _describe(rows[position])
    if change.rate_percent is not None:
        rows[position]["rate_percent"] = change.rate_percent
    if change.income_from is not None:
        rows[position]["income_from"] = change.income_from
    if change.income_to is not UNSET:
        rows[position]["income_to"] = change.income_to
    new = _describe(rows[position])
    if new == old:
        raise BusinessRuleError("Nothing to change: the slab already has these values", 422)
    validate_slab_set(rows)

    fy, regime = target.financial_year, target.regime
    existing_same_day = [s for s in base if s.effective_from == effective_from]
    if existing_same_day:  # a version already starts on this exact date: correct it in place (the audit trail keeps the old value)
        for s, r in zip(base, rows):
            s.income_from, s.income_to, s.rate_percent = r["income_from"], r["income_to"], r["rate_percent"]
        result = base
    else:  # a new version that starts on the new date; the old version stays exactly as it was
        n = _next_slab_id(db)
        result = []
        for i, r in enumerate(rows):
            slab = TaxSlab(slab_id=f"TS-{n + i:03d}", regime=regime, financial_year=fy, income_from=r["income_from"], income_to=r["income_to"],
                           rate_percent=r["rate_percent"], effective_from=effective_from, note=f"Changed by {changed_by} on {_now()[:10]}: {reason}"[:200])
            db.add(slab)
            result.append(slab)
    db.add(TaxRuleAudit(changed_at=_now(), changed_by=changed_by, rule_type="SLAB", rule_key=f"{regime}/{fy}/position {position + 1}",
                        effective_from=effective_from, old_value=old, new_value=new, reason=reason))
    db.flush()
    return sorted(result, key=lambda s: s.income_from)


def parameters_in_force(db: Session, on: date | None = None) -> list[TaxParameter]:
    latest: dict[str, TaxParameter] = {}
    for p in db.scalars(select(TaxParameter).order_by(TaxParameter.effective_from)):
        if on is None or p.effective_from <= on:
            latest[p.parameter] = p
    return sorted(latest.values(), key=lambda p: p.parameter)


def change_parameter(db: Session, parameter: str, value: Decimal, *, effective_from: date, reason: str, changed_by: str) -> TaxParameter:
    if parameter not in PARAMETER_LIMITS:
        raise not_found(f"Tax parameter {parameter}")
    low, high = PARAMETER_LIMITS[parameter]
    if value < low or (high is not None and value > high):
        raise BusinessRuleError(f"{parameter} must be between {low} and {high if high is not None else 'no limit'}")
    ensure_open_period(db, effective_from)
    in_force = next((p for p in parameters_in_force(db, effective_from) if p.parameter == parameter), None)
    exact = db.get(TaxParameter, (parameter, effective_from))
    old = None if in_force is None else f"{in_force.value:.2f}"
    if in_force is not None and in_force.value == value:
        raise BusinessRuleError("Nothing to change: the parameter already has this value", 422)
    if exact is not None:
        exact.value = value
        row = exact
    else:
        row = TaxParameter(parameter=parameter, effective_from=effective_from, value=value, note=f"Changed by {changed_by}: {reason}"[:300])
        db.add(row)
    db.add(TaxRuleAudit(changed_at=_now(), changed_by=changed_by, rule_type="PARAMETER", rule_key=parameter, effective_from=effective_from,
                        old_value=old, new_value=f"{value:.2f}", reason=reason))
    db.flush()
    return row
