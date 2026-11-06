"""The double-entry ledger (Task 9 / LF-09).

In plain words
  * Every money event is written as an ENTRY with two or more LINES. A line either DEBITS or CREDITS one account.
  * Debit and credit are just the left and right column. For one entry, total debits MUST equal total credits.
    That single rule is what stops money from silently appearing or disappearing.
  * Accounts grow on their "normal" side: assets and expenses grow with debits; liabilities, equity and income grow with credits.
  * The accounting equation always holds:  assets = liabilities + equity + (income - expenses).

The rules this module enforces
  1. An entry must balance, have at least 2 lines, and use only active, non-group accounts. Amounts have at most 2 decimals.
  2. A line has EITHER a debit OR a credit, never both, never negative, never zero.
  3. A posted entry is NEVER edited or deleted. A mistake is fixed by posting a REVERSAL (same lines, debit and credit swapped),
     then the correct entry. The history stays complete and auditable.
  4. Entries from business events (payroll runs, invoices, payments) can be posted only once.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..errors import BusinessRuleError, not_found
from ..models import Account, Department, JournalEntry, JournalLine

ZERO = Decimal("0.00")
ONCE_ONLY = {"PAYROLL_RUN", "INVOICE", "INVOICE_PAYMENT", "EXPENSE", "EXPENSE_PAYMENT"}  # source types that may be posted only once per source id


@dataclass(frozen=True)
class Line:
    account_code: str
    debit: Decimal = ZERO
    credit: Decimal = ZERO
    cost_center: str | None = None
    description: str | None = None


def financial_year_label(day: date) -> str:
    """1 Apr 2025 to 31 Mar 2026 -> '2025-26' (the format used in journal_entries)."""
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start}-{str(start + 1)[2:]}"


def _two_places(value: Decimal, what: str) -> Decimal:
    value = Decimal(value)
    if value != value.quantize(Decimal("0.01")):
        raise BusinessRuleError(f"{what} {value} has more than 2 decimal places")
    return value.quantize(Decimal("0.01"))


def validate_lines(db: Session, lines: list[Line]) -> tuple[Decimal, Decimal]:
    """Check an entry and return (total debit, total credit). Raises BusinessRuleError with a clear message."""
    if len(lines) < 2:
        raise BusinessRuleError("An entry needs at least 2 lines (something is debited, something else is credited)")
    accounts = {a.account_code: a for a in db.scalars(select(Account).where(Account.account_code.in_({l.account_code for l in lines})))}
    departments = {d for d in db.scalars(select(Department.department_id))}
    total_debit = total_credit = ZERO
    for number, line in enumerate(lines, start=1):
        acct = accounts.get(line.account_code)
        if acct is None:
            raise BusinessRuleError(f"Line {number}: unknown account {line.account_code}")
        if acct.is_group == "Y":
            raise BusinessRuleError(f"Line {number}: {acct.account_code} {acct.account_name} is a group account; post to one of its sub-accounts")
        if acct.is_active != "Y":
            raise BusinessRuleError(f"Line {number}: account {acct.account_code} is not active")
        debit, credit = _two_places(line.debit, f"Line {number} debit"), _two_places(line.credit, f"Line {number} credit")
        if debit < 0 or credit < 0:
            raise BusinessRuleError(f"Line {number}: amounts cannot be negative")
        if (debit > 0) == (credit > 0):
            raise BusinessRuleError(f"Line {number}: a line must have EITHER a debit OR a credit (not both, not neither)")
        if line.cost_center is not None and line.cost_center not in departments:
            raise BusinessRuleError(f"Line {number}: unknown cost centre {line.cost_center}")
        total_debit += debit
        total_credit += credit
    if total_debit != total_credit:
        raise BusinessRuleError(
            f"Entry does not balance: debits {total_debit:,.2f} but credits {total_credit:,.2f} (difference {abs(total_debit - total_credit):,.2f}). Nothing was posted."
        )
    return total_debit, total_credit


def _next_number(db: Session, column) -> int:
    top = db.scalar(select(func.max(column)))
    return int(top.split("-")[1]) + 1 if top else 1


def already_posted(db: Session, source_type: str, source_id: str) -> JournalEntry | None:
    return db.scalar(select(JournalEntry).where(JournalEntry.source_type == source_type, JournalEntry.source_id == source_id).limit(1))


def create_journal_entry(
    db: Session,
    *,
    entry_date: date,
    description: str,
    lines: list[Line],
    source_type: str = "MANUAL",
    source_id: str | None = None,
    idempotency_key: str | None = None,
    created_by: str | None = None,
    reverses_entry_id: str | None = None,
    reversal_of_source_id: str | None = None,
) -> JournalEntry:
    """Validate and post an entry. Does NOT commit (the caller does), so related changes succeed or fail together."""
    total_debit, total_credit = validate_lines(db, lines)
    if not description or not description.strip():
        raise BusinessRuleError("An entry needs a description")
    if source_id is None:
        source_id = f"MJ-{_next_manual_id(db):04d}"
    if source_type in ONCE_ONLY and already_posted(db, source_type, source_id):
        raise BusinessRuleError(f"{source_type} {source_id} is already posted to the ledger", 409)

    entry = JournalEntry(
        entry_id=f"JE-{_next_number(db, JournalEntry.entry_id):06d}",
        entry_date=entry_date,
        posting_period=entry_date.strftime("%Y-%m"),
        financial_year=financial_year_label(entry_date),
        description=description.strip(),
        source_type=source_type,
        source_id=source_id,
        idempotency_key=idempotency_key,
        status="POSTED",
        total_debit=total_debit,
        total_credit=total_credit,
        reversal_of_source_id=reversal_of_source_id,
        created_by=created_by,
        created_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        reverses_entry_id=reverses_entry_id,
    )
    db.add(entry)
    db.flush()
    first = _next_number(db, JournalLine.line_id)
    for i, line in enumerate(lines):
        db.add(
            JournalLine(
                line_id=f"JL-{first + i:06d}", entry_id=entry.entry_id, line_no=i + 1, account_code=line.account_code,
                debit=_two_places(line.debit, "debit"), credit=_two_places(line.credit, "credit"),
                cost_center_department_id=line.cost_center, line_description=line.description,
            )
        )
    db.flush()
    return entry


def _next_manual_id(db: Session) -> int:
    ids = [s for s in db.scalars(select(JournalEntry.source_id).where(JournalEntry.source_type == "MANUAL", JournalEntry.source_id.like("MJ-%")))]
    return max((int(s.split("-")[1]) for s in ids), default=0) + 1


def get_entry(db: Session, entry_id: str) -> JournalEntry:
    entry = db.get(JournalEntry, entry_id)
    if entry is None:
        raise not_found(f"Journal entry {entry_id}")
    return entry


def entry_lines(db: Session, entry_id: str) -> list[JournalLine]:
    return list(db.scalars(select(JournalLine).where(JournalLine.entry_id == entry_id).order_by(JournalLine.line_no)))


def reversal_of(db: Session, entry: JournalEntry) -> JournalEntry | None:
    """The entry that reverses this one, if any."""
    found = db.scalar(select(JournalEntry).where(JournalEntry.reverses_entry_id == entry.entry_id).limit(1))
    if found:
        return found
    return db.scalar(  # reversals that came with the dataset only know the source id of what they reverse
        select(JournalEntry).where(JournalEntry.reversal_of_source_id == entry.source_id, JournalEntry.source_type == entry.source_type,
                                   JournalEntry.entry_id != entry.entry_id).limit(1)
    )


def reverse_entry(db: Session, entry_id: str, *, entry_date: date, created_by: str | None, reason: str) -> JournalEntry:
    """Correct a posted entry the only allowed way: post the mirror image (debits and credits swapped)."""
    original = get_entry(db, entry_id)
    if not reason or not reason.strip():
        raise BusinessRuleError("A reversal needs a reason")
    if original.reverses_entry_id or original.reversal_of_source_id:
        raise BusinessRuleError("This entry is itself a reversal; reverse nothing twice. Post a new correct entry instead", 409)
    if reversal_of(db, original):
        raise BusinessRuleError(f"{entry_id} has already been reversed", 409)
    if entry_date < original.entry_date:
        raise BusinessRuleError("A reversal cannot be dated before the entry it reverses")
    mirrored = [
        Line(l.account_code, debit=l.credit, credit=l.debit, cost_center=l.cost_center_department_id, description=f"Reversal: {l.line_description or ''}".strip())
        for l in entry_lines(db, entry_id)
    ]
    return create_journal_entry(
        db, entry_date=entry_date, description=f"Reversal of {original.entry_id} ({original.description}): {reason.strip()}", lines=mirrored,
        source_type="REVERSAL", source_id=f"REV-{original.entry_id}", created_by=created_by,
        reverses_entry_id=original.entry_id, reversal_of_source_id=original.source_id,
    )


# ------------------------------------------------------------------ balances
def _children(accounts: list[Account]) -> dict[str | None, list[str]]:
    kids: dict[str | None, list[str]] = {}
    for a in accounts:
        kids.setdefault(a.parent_code, []).append(a.account_code)
    return kids


def _leaf_codes(code: str, kids: dict[str | None, list[str]]) -> list[str]:
    below = kids.get(code, [])
    return [code] if not below else [leaf for child in below for leaf in _leaf_codes(child, kids)]


def account_balance(db: Session, account_code: str, as_of: date | None = None) -> dict:
    """Balance of an account on a date: everything posted on or before that day. A group account adds up its sub-accounts.
    `balance` is in the account's natural direction (debit-normal: debits - credits; credit-normal: credits - debits)."""
    accounts = list(db.scalars(select(Account)))
    acct = next((a for a in accounts if a.account_code == account_code), None)
    if acct is None:
        raise not_found(f"Account {account_code}")
    codes = _leaf_codes(account_code, _children(accounts))
    stmt = select(func.coalesce(func.sum(JournalLine.debit), 0), func.coalesce(func.sum(JournalLine.credit), 0)).join(
        JournalEntry, JournalEntry.entry_id == JournalLine.entry_id).where(JournalLine.account_code.in_(codes))
    if as_of is not None:
        stmt = stmt.where(JournalEntry.entry_date <= as_of)
    debit, credit = (Decimal(str(x)).quantize(Decimal("0.01")) for x in db.execute(stmt).one())
    balance = debit - credit if acct.normal_balance == "DEBIT" else credit - debit
    return {"account_code": acct.account_code, "account_name": acct.account_name, "account_type": acct.account_type,
            "normal_balance": acct.normal_balance, "is_group": acct.is_group == "Y", "as_of": as_of, "debit_total": debit, "credit_total": credit,
            "balance": balance}


def trial_balance(db: Session, as_of: date | None = None) -> dict:
    """Every posting account with its debit and credit totals, plus the accounting-equation check."""
    stmt = select(JournalLine.account_code, func.sum(JournalLine.debit), func.sum(JournalLine.credit)).join(
        JournalEntry, JournalEntry.entry_id == JournalLine.entry_id).group_by(JournalLine.account_code)
    if as_of is not None:
        stmt = stmt.where(JournalEntry.entry_date <= as_of)
    totals = {code: (Decimal(str(d)), Decimal(str(c))) for code, d, c in db.execute(stmt)}
    rows, td, tc = [], ZERO, ZERO
    by_type: dict[str, Decimal] = {}
    for a in db.scalars(select(Account).where(Account.is_group == "N").order_by(Account.account_code)):
        d, c = totals.get(a.account_code, (ZERO, ZERO))
        if d == 0 and c == 0:
            continue
        rows.append({"account_code": a.account_code, "account_name": a.account_name, "account_type": a.account_type, "debit": d, "credit": c})
        td, tc = td + d, tc + c
        by_type[a.account_type] = by_type.get(a.account_type, ZERO) + (d - c)  # net debit
    net = lambda t: by_type.get(t, ZERO)
    assets, liabilities, equity = net("ASSET"), -net("LIABILITY"), -net("EQUITY")
    income, expenses = -net("INCOME"), net("EXPENSE")
    return {"as_of": as_of, "rows": rows, "total_debit": td, "total_credit": tc, "balanced": td == tc,
            "assets": assets, "liabilities": liabilities, "equity": equity, "income": income, "expenses": expenses,
            "equation_holds": assets == liabilities + equity + income - expenses}

