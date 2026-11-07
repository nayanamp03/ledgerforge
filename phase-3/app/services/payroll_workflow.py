"""Task 12: payroll run workflow and atomic ledger posting."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from ..errors import BusinessRuleError
from ..models import PayrollRun
from . import payroll_run
from . import payroll_posting
from .ledger import reverse_entry

ZERO = Decimal("0.00")


def _get_run(db: Session, run_id: str) -> PayrollRun:
    return payroll_run.get_run(db, run_id)


def process_run(db: Session, run_id: str) -> PayrollRun:
    """Calculate payroll for every employee and move DRAFT to PROCESSED."""
    run = _get_run(db, run_id)
    if run.status != "DRAFT":
        raise BusinessRuleError(
            f"Only DRAFT payroll runs can be processed (current status: {run.status})",
            409,
        )

    results = [result for _role, result in payroll_run.calculate_run(db, run_id)]
    if not results:
        raise BusinessRuleError("Cannot process a payroll run with no employees", 422)

    run.employees_paid = len(results)
    run.total_gross = sum((r.gross_pay for r in results), ZERO)
    run.total_deductions = sum((r.total_deductions for r in results), ZERO)
    run.total_net = sum((r.net_pay for r in results), ZERO)
    run.total_employer_contributions = sum(
        (r.pf_employer + r.esi_employer for r in results), ZERO
    )
    run.total_employer_cost = sum((r.employer_cost for r in results), ZERO)
    run.status = "PROCESSED"
    if not run.idempotency_key:
        run.idempotency_key = f"payroll:{run.period_start:%Y-%m}:TASK12"
    run.calculation_version = run.calculation_version or "task12-v1"
    db.flush()
    return run


def approve_run(
    db: Session, run_id: str, *, approved_by: str
) -> tuple[PayrollRun, object]:
    """Approve a processed run and post its payroll journal entry atomically."""
    run = _get_run(db, run_id)
    if run.status != "PROCESSED":
        raise BusinessRuleError(
            f"Only PROCESSED payroll runs can be approved (current status: {run.status})",
            409,
        )
    if not approved_by.strip():
        raise BusinessRuleError("Approver ID is required")

    entry = payroll_posting.post_payroll_run(db, run_id, approved_by)
    run.approved_by = approved_by
    run.approved_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    run.status = "APPROVED"
    db.flush()
    return run, entry


def pay_run(
    db: Session, run_id: str, *, paid_date: date
) -> PayrollRun:
    """Mark an approved payroll run as paid."""
    run = _get_run(db, run_id)
    if run.status != "APPROVED":
        raise BusinessRuleError(
            f"Only APPROVED payroll runs can be paid (current status: {run.status})",
            409,
        )
    if run.journal_entry_id is None:
        raise BusinessRuleError("Approved payroll run has no journal entry", 409)
    if paid_date < run.period_end:
        raise BusinessRuleError("Payment date cannot precede the payroll period end")

    run.pay_date = paid_date
    run.status = "PAID"
    db.flush()
    return run


def reverse_payroll_run(
    db: Session,
    run_id: str,
    *,
    reversed_by: str,
    reversal_date: date,
    reason: str,
) -> tuple[PayrollRun, object]:
    """Reverse the posted payroll entry and mark the run REVERSED."""
    run = _get_run(db, run_id)
    if run.status not in {"APPROVED", "PAID"}:
        raise BusinessRuleError(
            f"Only APPROVED or PAID payroll runs can be reversed (current status: {run.status})",
            409,
        )
    if not run.journal_entry_id:
        raise BusinessRuleError("Payroll run has no journal entry to reverse", 409)

    entry = reverse_entry(
        db,
        run.journal_entry_id,
        entry_date=reversal_date,
        created_by=reversed_by,
        reason=reason,
    )
    run.status = "REVERSED"
    db.flush()
    return run, entry
