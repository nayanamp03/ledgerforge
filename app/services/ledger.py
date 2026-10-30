"""Double-entry ledger services for Task 9."""

from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import event, inspect, select
from sqlalchemy.orm import Session

from app.models import (
    ChartOfAccount,
    JournalEntry,
    JournalLine,
    PayrollItem,
    PayrollRun,
)
@event.listens_for(Session, "before_flush")
def prevent_posted_entry_changes(session, flush_context, instances):
    """Prevent ORM edits and deletions of posted journal entries and lines."""

    for obj in session.dirty:
        if isinstance(obj, JournalEntry):
            state = inspect(obj)
            status_history = state.attrs.status.history

            was_posted = (
                "POSTED" in status_history.deleted
                if status_history.has_changes()
                else obj.status == "POSTED"
            )

            if was_posted and session.is_modified(obj, include_collections=False):
                raise ValueError(
                    "Posted journal entries are immutable; create a reversal entry."
                )

        elif isinstance(obj, JournalLine):
            entry = session.get(JournalEntry, obj.entry_id)

            if entry is not None and entry.status == "POSTED":
                if session.is_modified(obj, include_collections=False):
                    raise ValueError(
                        "Lines belonging to posted journal entries cannot be edited."
                    )
    for obj in session.new:
        if isinstance(obj, JournalLine):
            entry = session.get(JournalEntry, obj.entry_id)

            if entry is not None and entry.status == "POSTED":
                raise ValueError(
                    "Cannot add lines to a posted journal entry; "
                    "create a reversal entry."
                )

    for obj in session.deleted:
        if isinstance(obj, JournalEntry) and obj.status == "POSTED":
            raise ValueError("Posted journal entries cannot be deleted.")

        if isinstance(obj, JournalLine):
            entry = session.get(JournalEntry, obj.entry_id)

            if entry is not None and entry.status == "POSTED":
                raise ValueError(
                    "Lines belonging to posted journal entries cannot be deleted."
                )

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def _money(value) -> Decimal:
    """Convert an amount to two-decimal-place Decimal without using float."""
    if isinstance(value, float):
        raise ValueError("Use Decimal or a string for monetary amounts, not float.")
    amount = Decimal(str(value)).quantize(CENT)
    if amount < ZERO:
        raise ValueError("Amounts cannot be negative.")
    return amount


def create_journal_entry(
    db: Session,
    entry_date: date,
    description: str,
    lines: list[dict],
    reversal_of_entry_id: str | None = None,
) -> JournalEntry:
    """Create a posted, balanced journal entry. Posted entries are immutable."""
    if len(lines) < 2:
        raise ValueError("A journal entry requires at least two lines.")

    prepared = []
    total_debit = ZERO
    total_credit = ZERO

    for line in lines:
        account_code = str(line["account_code"])
        debit = _money(line.get("debit", ZERO))
        credit = _money(line.get("credit", ZERO))

        if debit > ZERO and credit > ZERO:
            raise ValueError("A journal line cannot contain both a debit and a credit.")
        if debit == ZERO and credit == ZERO:
            raise ValueError("Each journal line must have a debit or credit amount.")

        account = db.get(ChartOfAccount, account_code)
        if account is None:
            raise ValueError(f"Unknown account code: {account_code}")
        if not account.is_active:
            raise ValueError(f"Account is inactive: {account_code}")

        total_debit += debit
        total_credit += credit
        prepared.append(
            {
                "account_code": account_code,
                "description": line.get("description"),
                "debit": debit,
                "credit": credit,
            }
        )

    if total_debit != total_credit:
        raise ValueError(
            f"Unbalanced journal entry: debits={total_debit:.2f}, "
            f"credits={total_credit:.2f}, difference={total_debit - total_credit:.2f}"
        )
    if total_debit <= ZERO:
        raise ValueError("A journal entry must have a positive total amount.")

    if reversal_of_entry_id:
        original = db.get(JournalEntry, reversal_of_entry_id)
        if original is None:
            raise ValueError(f"Original entry not found: {reversal_of_entry_id}")
        if original.status != "POSTED":
            raise ValueError("Only a posted entry can be reversed.")

        existing_reversal = db.scalar(
            select(JournalEntry.entry_id).where(
                JournalEntry.reversal_of_entry_id == reversal_of_entry_id
            )
        )
        if existing_reversal:
            raise ValueError(
                f"Entry {reversal_of_entry_id} already has reversal {existing_reversal}."
            )

        original_lines = db.scalars(
            select(JournalLine).where(JournalLine.entry_id == reversal_of_entry_id)
        ).all()
        expected = sorted(
            (
                row.account_code,
                row.debit,
                row.credit,
            )
            for row in original_lines
        )
        actual = sorted(
            (
                row["account_code"],
                row["debit"],
                row["credit"],
            )
            for row in prepared
        )
        reversed_expected = sorted(
            (account, credit, debit) for account, debit, credit in expected
        )
        if actual != reversed_expected:
            raise ValueError(
                "Reversal lines must exactly reverse the original entry's accounts and amounts."
            )

    entry_id = f"JE-{uuid4().hex[:9].upper()}"
    entry = JournalEntry(
        entry_id=entry_id,
        entry_date=entry_date,
        description=description,
        status="POSTED",
        reversal_of_entry_id=reversal_of_entry_id,
        created_at=datetime.now().isoformat(timespec="seconds"),
    )
    db.add(entry)

    for item in prepared:
        db.add(
            JournalLine(
                line_id=f"JL-{uuid4().hex[:16].upper()}",
                entry_id=entry_id,
                account_code=item["account_code"],
                description=item["description"],
                debit=item["debit"],
                credit=item["credit"],
            )
        )

    db.flush()
    return entry


def account_balance(db: Session, account_code: str, as_of: date) -> Decimal:
    """Return an account's balance through the specified date."""
    account = db.get(ChartOfAccount, account_code)
    if account is None:
        raise ValueError(f"Unknown account code: {account_code}")

    totals = db.execute(
        select(
            JournalLine.debit,
            JournalLine.credit,
        )
        .join(JournalEntry, JournalEntry.entry_id == JournalLine.entry_id)
        .where(
            JournalLine.account_code == account_code,
            JournalEntry.entry_date <= as_of,
            JournalEntry.status == "POSTED",
        )
    ).all()

    debits = sum((row.debit for row in totals), ZERO)
    credits = sum((row.credit for row in totals), ZERO)

    if account.normal_balance.upper() == "DEBIT":
        return (debits - credits).quantize(CENT)
    if account.normal_balance.upper() == "CREDIT":
        return (credits - debits).quantize(CENT)

    raise ValueError(
        f"Invalid normal_balance for {account_code}: {account.normal_balance}"
    )


def update_posted_entry(*args, **kwargs):
    """Posted entries cannot be edited. Create a reversal instead."""
    raise ValueError("Posted journal entries are immutable; create a reversal entry.")


def delete_posted_entry(*args, **kwargs):
    """Posted entries cannot be deleted."""
    raise ValueError("Posted journal entries cannot be deleted.")

def post_payroll_run(db: Session, run_id: str) -> JournalEntry:
    """Post a payroll run to the ledger exactly once."""

    run = db.get(PayrollRun, run_id)
    if run is None:
        raise ValueError(f"Payroll run not found: {run_id}")

    if run.status != "PAID":
        raise ValueError(
            f"Payroll run {run_id} must have status PAID; found {run.status}."
        )

    if run.journal_entry_id:
        existing = db.get(JournalEntry, run.journal_entry_id)
        if existing is not None:
            raise ValueError(
                f"Payroll run {run_id} is already linked to "
                f"journal entry {run.journal_entry_id}."
            )
        raise ValueError(
            f"Payroll run {run_id} has stale journal reference "
            f"{run.journal_entry_id}; investigate before posting."
        )

    items = db.scalars(
        select(PayrollItem).where(PayrollItem.run_id == run_id)
    ).all()

    if not items:
        raise ValueError(f"No payroll items found for run {run_id}.")

    def total(field: str) -> Decimal:
        return sum(
            (Decimal(str(getattr(item, field))) for item in items),
            ZERO,
        ).quantize(CENT)

    earned_fixed = total("earned_fixed_pay")
    overtime = total("overtime_pay")
    variable = total("variable_pay")
    employee_pf = total("pf_employee")
    employee_esi = total("esi_employee")
    professional_tax = total("professional_tax")
    tds = total("tds")
    other_deductions = total("other_deductions")
    net_pay = total("net_pay")
    employer_pf = total("pf_employer")
    employer_esi = total("esi_employer")

    employer_cost = (
        earned_fixed + overtime + variable + employer_pf + employer_esi
    ).quantize(CENT)

    if employer_cost != Decimal(str(run.total_employer_cost)).quantize(CENT):
        raise ValueError(
            f"Payroll employer-cost mismatch for {run_id}: "
            f"items={employer_cost:.2f}, run={run.total_employer_cost:.2f}."
        )

    if net_pay != Decimal(str(run.total_net)).quantize(CENT):
        raise ValueError(
            f"Payroll net-pay mismatch for {run_id}: "
            f"items={net_pay:.2f}, run={run.total_net:.2f}."
        )

    lines = []

    def add_line(account_code: str, description: str, debit=ZERO, credit=ZERO):
        debit = Decimal(str(debit)).quantize(CENT)
        credit = Decimal(str(credit)).quantize(CENT)

        if debit == ZERO and credit == ZERO:
            return

        lines.append(
            {
                "account_code": account_code,
                "description": description,
                "debit": debit,
                "credit": credit,
            }
        )

    add_line("5001", "Earned fixed pay", debit=earned_fixed)
    add_line("5002", "Overtime pay", debit=overtime)
    add_line("5003", "Variable pay and bonuses", debit=variable)
    add_line("5004", "Employer PF contribution", debit=employer_pf)
    add_line("5005", "Employer ESI contribution", debit=employer_esi)

    add_line("2100", "Net salaries payable", credit=net_pay)
    add_line("2110", "Employee and employer PF payable",
             credit=employee_pf + employer_pf)
    add_line("2120", "Employee and employer ESI payable",
             credit=employee_esi + employer_esi)
    add_line("2130", "TDS payable", credit=tds)
    add_line("2140", "Professional tax payable", credit=professional_tax)
    add_line("2150", "Other payroll deductions payable",
             credit=other_deductions)

    entry_date = run.pay_date or run.period_end

    try:
        entry = create_journal_entry(
            db,
            entry_date,
            f"Payroll accrual {run_id}",
            lines,
        )
        run.journal_entry_id = entry.entry_id
        db.commit()
        db.refresh(entry)
        return entry
    except Exception:
        db.rollback()
        raise
