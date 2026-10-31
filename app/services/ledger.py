"""The double-entry ledger (Task 9 / LF-09).

The rules, in plain words:
  * Every entry has at least two lines. Each line is a debit OR a credit, never both, never negative.
  * Total debits must equal total credits. Otherwise the entry is refused, with a message saying by how much.
  * Money is Decimal with at most 2 decimals. Nothing is rounded silently.
  * Entries post only to postable accounts (not group headings) that are active.
  * A posted entry is never edited or deleted (the model refuses it). To correct a mistake you POST A REVERSAL:
    a new entry with every debit and credit swapped. The history stays complete.

Like salary.py and leave.py, these functions only flush. The caller (router, test, script) commits.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..errors import BusinessRuleError, not_found
from ..models import ChartAccount, Department, JournalEntry, JournalLine

SOURCE_TYPES = {
    "PAYROLL_RUN", "SALARY_PAYMENT", "STATUTORY_REMITTANCE", "INVOICE", "INVOICE_PAYMENT", "EXPENSE",
    "EXPENSE_PAYMENT", "GST_SETTLEMENT", "DEPRECIATION", "BANK_CHARGES", "INTEREST", "MANUAL", "OPENING",
}
TWO_PLACES = Decimal("0.01")
ZERO = Decimal("0.00")


@dataclass
class LineIn:
    account_code: int
    debit: Decimal | int | str = 0
    credit: Decimal | int | str = 0
    cost_center_department_id: str | None = None
    description: str | None = None


# ---------------------------------------------------------------- pure helpers (no database)
def money(value, label: str) -> Decimal:
    """Exact money: at most 2 decimals, finite, never a float surprise."""
    try:
        d = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise BusinessRuleError(f"{label} is not a number: {value!r}")
    if not d.is_finite():
        raise BusinessRuleError(f"{label} is not a finite number")
    if d != d.quantize(TWO_PLACES):
        raise BusinessRuleError(f"{label} has more than 2 decimal places ({d}); amounts are never rounded silently")
    return d.quantize(TWO_PLACES)


def financial_year_of(day: date) -> str:
    """Indian financial year runs April to March: 2026-03-31 is '2025-26', 2026-04-01 is '2026-27'."""
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start}-{str(start + 1)[-2:]}"


def posting_period_of(day: date) -> str:
    return day.strftime("%Y-%m")


def _inr(amount: Decimal) -> str:
    return f"{amount:,.2f}"


def check_lines(lines: list[LineIn]) -> list[tuple[LineIn, Decimal, Decimal]]:
    """Shape and balance rules that need no database. Returns (line, debit, credit) with exact money."""
    if len(lines) < 2:
        raise BusinessRuleError("An entry needs at least two lines (one debit side and one credit side)")
    checked = []
    for n, line in enumerate(lines, start=1):
        debit = money(line.debit, f"Line {n} debit")
        credit = money(line.credit, f"Line {n} credit")
        if debit < 0 or credit < 0:
            raise BusinessRuleError(f"Line {n}: amounts cannot be negative")
        if debit > 0 and credit > 0:
            raise BusinessRuleError(f"Line {n}: a line is a debit or a credit, not both")
        if debit == 0 and credit == 0:
            raise BusinessRuleError(f"Line {n}: a line needs a debit or a credit amount")
        checked.append((line, debit, credit))
    total_debit = sum((d for _, d, _ in checked), ZERO)
    total_credit = sum((c for _, _, c in checked), ZERO)
    if total_debit != total_credit:
        raise BusinessRuleError(
            f"Entry does not balance: debits are {_inr(total_debit)} but credits are {_inr(total_credit)} "
            f"(difference {_inr(abs(total_debit - total_credit))}). Every debit needs an equal credit."
        )
    return checked


# ---------------------------------------------------------------- write
def _next_number(db: Session, column, prefix: str) -> int:
    top = db.scalar(select(func.max(column)).where(column.like(f"{prefix}%")))
    return int(top[len(prefix):]) + 1 if top else 1


def next_manual_source_id(db: Session) -> str:
    top = db.scalar(select(func.max(JournalEntry.source_id)).where(JournalEntry.source_id.like("MJ-%")))
    return f"MJ-{(int(top[3:]) + 1 if top else 1):04d}"


def create_journal_entry(
    db: Session,
    lines: list[LineIn],
    entry_date: date,
    description: str,
    source_type: str,
    source_id: str,
    created_by: str,
    reversal_of_source_id: str | None = None,
    created_at: datetime | None = None,
) -> JournalEntry:
    """Validate, then post. Nothing is written unless every rule passes. Does NOT commit."""
    if source_type not in SOURCE_TYPES:
        raise BusinessRuleError(f"Unknown source_type {source_type}")
    if not description or not description.strip():
        raise BusinessRuleError("An entry needs a description")
    if not created_by or not created_by.strip():
        raise BusinessRuleError("An entry needs created_by")
    checked = check_lines(lines)

    codes = {line.account_code for line, _, _ in checked}
    accounts = {a.account_code: a for a in db.scalars(select(ChartAccount).where(ChartAccount.account_code.in_(codes)))}
    for n, (line, _, _) in enumerate(checked, start=1):
        acc = accounts.get(line.account_code)
        if acc is None:
            raise BusinessRuleError(f"Line {n}: account {line.account_code} does not exist")
        if acc.is_group == "Y":
            raise BusinessRuleError(f"Line {n}: {acc.account_code} {acc.account_name} is a heading; post to one of its accounts instead")
        if acc.is_active != "Y":
            raise BusinessRuleError(f"Line {n}: account {acc.account_code} {acc.account_name} is not active")
    departments = {l.cost_center_department_id for l, _, _ in checked if l.cost_center_department_id}
    if departments:
        known = set(db.scalars(select(Department.department_id).where(Department.department_id.in_(departments))))
        if departments - known:
            raise BusinessRuleError(f"Unknown cost centre department(s): {sorted(departments - known)}")

    total = sum((d for _, d, _ in checked), ZERO)
    entry_no = _next_number(db, JournalEntry.entry_id, "JE-")
    line_no = _next_number(db, JournalLine.line_id, "JL-")
    entry = JournalEntry(
        entry_id=f"JE-{entry_no:06d}",
        entry_date=entry_date,
        posting_period=posting_period_of(entry_date),
        financial_year=financial_year_of(entry_date),
        description=description.strip()[:255],
        source_type=source_type,
        source_id=source_id,
        status="POSTED",
        total_debit=total,
        total_credit=total,
        reversal_of_source_id=reversal_of_source_id,
        created_by=created_by.strip(),
        created_at=created_at or datetime.now().replace(microsecond=0),
    )
    db.add(entry)
    db.flush()  # the entry must exist before its lines
    for n, (line, debit, credit) in enumerate(checked, start=1):
        db.add(
            JournalLine(
                line_id=f"JL-{line_no + n - 1:06d}",
                entry_id=entry.entry_id,
                line_no=n,
                account_code=line.account_code,
                debit=debit,
                credit=credit,
                cost_center_department_id=line.cost_center_department_id,
                line_description=(line.description or None) and line.description[:255],
            )
        )
    db.flush()
    return entry


def lines_of(db: Session, entry_id: str) -> list[JournalLine]:
    return list(db.scalars(select(JournalLine).where(JournalLine.entry_id == entry_id).order_by(JournalLine.line_no)))


def reverse_journal_entry(
    db: Session, entry_id: str, created_by: str, reason: str, entry_date: date | None = None, created_at: datetime | None = None
) -> JournalEntry:
    """The only way to correct a posted entry: a new entry with every debit and credit swapped."""
    original = db.get(JournalEntry, entry_id)
    if original is None:
        raise not_found("Journal entry")
    if original.source_id.startswith("REV-"):
        raise BusinessRuleError("A reversing entry cannot itself be reversed; post a new correct entry instead", 409)
    done = db.scalar(select(JournalEntry.entry_id).where(JournalEntry.source_id == f"REV-{entry_id}"))
    if done:
        raise BusinessRuleError(f"{entry_id} was already reversed by {done}", 409)
    if not reason or not reason.strip():
        raise BusinessRuleError("A reversal needs a reason")
    entry_date = entry_date or date.today()
    if entry_date < original.entry_date:
        raise BusinessRuleError(f"A reversal cannot be dated before the entry it reverses ({original.entry_date})")

    swapped = [
        LineIn(l.account_code, debit=l.credit, credit=l.debit, cost_center_department_id=l.cost_center_department_id, description=l.line_description)
        for l in lines_of(db, entry_id)
    ]
    return create_journal_entry(
        db, swapped, entry_date, f"Reversal of {entry_id}: {reason.strip()}", "MANUAL", f"REV-{entry_id}", created_by,
        reversal_of_source_id=original.source_id, created_at=created_at,
    )


# ---------------------------------------------------------------- read
def _postable_codes_under(accounts: dict[int, ChartAccount], code: int) -> list[int]:
    """A group account is the sum of everything beneath it; a normal account is just itself."""
    acc = accounts[code]
    if acc.is_group == "N":
        return [code]
    return [c for child in accounts.values() if child.parent_code == code for c in _postable_codes_under(accounts, child.account_code)]


def _totals(db: Session, codes: list[int], on: date | None) -> tuple[Decimal, Decimal]:
    stmt = (
        select(func.coalesce(func.sum(JournalLine.debit), 0), func.coalesce(func.sum(JournalLine.credit), 0))
        .join(JournalEntry, JournalEntry.entry_id == JournalLine.entry_id)
        .where(JournalLine.account_code.in_(codes))
    )
    if on is not None:
        stmt = stmt.where(JournalEntry.entry_date <= on)
    debit, credit = db.execute(stmt).one()
    return Decimal(debit).quantize(TWO_PLACES), Decimal(credit).quantize(TWO_PLACES)


def account_balance(db: Session, account_code: int, on: date | None = None) -> dict:
    """Balance of an account on a date (all entries dated on or before it), on the side where it normally grows."""
    accounts = {a.account_code: a for a in db.scalars(select(ChartAccount))}
    acc = accounts.get(account_code)
    if acc is None:
        raise not_found("Account")
    debit, credit = _totals(db, _postable_codes_under(accounts, account_code), on)
    balance = debit - credit if acc.normal_balance == "DEBIT" else credit - debit
    return {
        "account_code": acc.account_code, "account_name": acc.account_name, "normal_balance": acc.normal_balance,
        "as_of": on, "debit_total": debit, "credit_total": credit, "balance": balance,
    }


def trial_balance(db: Session, on: date | None = None) -> dict:
    """Every account with activity, plus the proof that the books balance and the accounting equation holds."""
    stmt = (
        select(JournalLine.account_code, func.sum(JournalLine.debit), func.sum(JournalLine.credit))
        .join(JournalEntry, JournalEntry.entry_id == JournalLine.entry_id)
        .group_by(JournalLine.account_code)
        .order_by(JournalLine.account_code)
    )
    if on is not None:
        stmt = stmt.where(JournalEntry.entry_date <= on)
    accounts = {a.account_code: a for a in db.scalars(select(ChartAccount))}
    rows, by_type = [], {t: ZERO for t in ("ASSET", "LIABILITY", "EQUITY", "INCOME", "EXPENSE")}
    total_debit = total_credit = ZERO
    for code, d, c in db.execute(stmt):
        d, c = Decimal(d).quantize(TWO_PLACES), Decimal(c).quantize(TWO_PLACES)
        net = d - c
        acc = accounts[code]
        rows.append({
            "account_code": code, "account_name": acc.account_name, "account_type": acc.account_type,
            "debit_total": d, "credit_total": c,
            "debit_balance": net if net > 0 else ZERO, "credit_balance": -net if net < 0 else ZERO,
        })
        total_debit += net if net > 0 else ZERO
        total_credit += -net if net < 0 else ZERO
        by_type[acc.account_type] += net  # debit-positive; flipped below for credit-side types
    assets, expenses = by_type["ASSET"], by_type["EXPENSE"]
    liabilities, equity, income = -by_type["LIABILITY"], -by_type["EQUITY"], -by_type["INCOME"]
    return {
        "as_of": on, "rows": rows, "total_debit": total_debit, "total_credit": total_credit, "balanced": total_debit == total_credit,
        "equation": {
            "assets": assets, "liabilities": liabilities, "equity": equity, "income": income, "expenses": expenses,
            "holds": assets == liabilities + equity + (income - expenses),  # assets = liabilities + equity + (income - expenses)
        },
    }
