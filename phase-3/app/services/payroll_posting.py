"""Posts a payroll run to the ledger (Task 9 / LF-09). The amounts come from the payroll ENGINE (Task 7), per department.

Posting rule (the same as the official data):
  Debit  5001 Salaries & Wages          earned fixed pay          } one line per department
  Debit  5002 Overtime Expense          overtime pay              } (cost centre), zero lines left out
  Debit  5003 Incentives & Bonus        variable pay              }
  Debit  5004 Employer PF Contribution  employer PF               }
  Debit  5005 Employer ESI Contribution employer ESI              }
  Credit 2100 Salaries Payable          net pay (what the employees receive)
  Credit 2110 PF Payable                employee PF + employer PF
  Credit 2120 ESI Payable               employee ESI + employer ESI
  Credit 2130 TDS on Salary Payable     TDS
  Credit 2140 Professional Tax Payable  professional tax
  Credit 1300 Employee Advances & Loans other deductions recovered
Total debits = gross pay + employer PF + employer ESI = the run's employer cost. Total credits are the same, so it balances.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..errors import BusinessRuleError
from ..models import JournalEntry, PayrollRun
from .ledger import Line, already_posted, create_journal_entry, entry_lines
from .payroll_run import calculate_run_by_department, get_run

ZERO = Decimal("0.00")
EXPENSES = [("5001", "earned_fixed_pay", "Salaries & Wages"), ("5002", "overtime_pay", "Overtime Expense"),
            ("5003", "variable_pay", "Incentives & Bonus"), ("5004", "pf_employer", "Employer PF Contribution"),
            ("5005", "esi_employer", "Employer ESI Contribution")]


def build_payroll_lines(db: Session, run_id: str) -> list[Line]:
    per_dept: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    totals: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for dept, r in calculate_run_by_department(db, run_id):
        for _acct, field, _name in EXPENSES:
            per_dept[dept][field] += getattr(r, field)
        for field in ("net_pay", "pf_employee", "pf_employer", "esi_employee", "esi_employer", "tds", "professional_tax", "other_deductions"):
            totals[field] += getattr(r, field)

    lines: list[Line] = []
    for dept in sorted(per_dept):
        for acct, field, name in EXPENSES:
            amount = per_dept[dept][field]
            if amount > 0:
                lines.append(Line(acct, debit=amount, cost_center=dept, description=f"{name} - {dept}"))
    credits = [
        ("2100", totals["net_pay"], "Net salaries payable"),
        ("2110", totals["pf_employee"] + totals["pf_employer"], "PF payable (employee + employer)"),
        ("2120", totals["esi_employee"] + totals["esi_employer"], "ESI payable (employee + employer)"),
        ("2130", totals["tds"], "TDS on salary payable"),
        ("2140", totals["professional_tax"], "Professional tax payable"),
        ("1300", totals["other_deductions"], "Recovery of employee advances"),
    ]
    lines += [Line(acct, credit=amount, description=text) for acct, amount, text in credits if amount > 0]
    return lines


def post_payroll_run(db: Session, run_id: str, created_by: str | None) -> JournalEntry:
    run = get_run(db, run_id)
    if not run.idempotency_key:
        run.idempotency_key = f"payroll:{run.period_start:%Y-%m}:TASK12"
    if already_posted(db, "PAYROLL_RUN", run_id):
        raise BusinessRuleError(f"Payroll run {run_id} is already posted to the ledger. Reverse that entry first if it was wrong", 409)
    entry = create_journal_entry(
        db,
        entry_date=run.period_end,
        description=f"Payroll posting {run_id}",
        lines=build_payroll_lines(db, run_id),
        source_type="PAYROLL_RUN",
        source_id=run_id,
        idempotency_key=run.idempotency_key,
        created_by=created_by,
    )

    run.journal_entry_id = entry.entry_id  # link the run to its entry (this is allowed: payroll_runs is not the ledger)
    return entry


def compare_with_posted(db: Session, run_id: str) -> dict:
    """Does what the ENGINE would post equal what is ALREADY in the ledger for this run?"""
    posted = already_posted(db, "PAYROLL_RUN", run_id)
    mine = sorted((l.account_code, l.cost_center or "", l.debit, l.credit) for l in build_payroll_lines(db, run_id))
    if posted is None:
        return {"run_id": run_id, "posted": False, "entry_id": None, "matches_posted": None, "engine_lines": len(mine)}
    theirs = sorted((l.account_code, l.cost_center_department_id or "", l.debit, l.credit) for l in entry_lines(db, posted.entry_id))
    return {"run_id": run_id, "posted": True, "entry_id": posted.entry_id, "matches_posted": mine == theirs, "engine_lines": len(mine)}

def reconcile_payroll(db: Session) -> dict:
    """Compare payroll engine results with posted ledger entries for every run."""
    runs = db.scalars(
        select(PayrollRun).order_by(PayrollRun.run_id)
    ).all()

    posted_count = 0
    not_posted_count = 0
    all_match = True
    largest_difference = ZERO

    for run in runs:
        posted_entry = already_posted(db, "PAYROLL_RUN", run.run_id)

        if posted_entry is None:
            not_posted_count += 1
            all_match = False
            continue

        posted_count += 1

        expected_lines = build_payroll_lines(db, run.run_id)
        actual_lines = entry_lines(db, posted_entry.entry_id)

        expected_amounts = defaultdict(lambda: ZERO)
        actual_amounts = defaultdict(lambda: ZERO)

        for line in expected_lines:
            center = line.cost_center or ""

            if line.debit:
                expected_amounts[
                    (line.account_code, center, "debit")
                ] += line.debit

            if line.credit:
                expected_amounts[
                    (line.account_code, center, "credit")
                ] += line.credit

        for line in actual_lines:
            center = line.cost_center_department_id or ""

            if line.debit:
                actual_amounts[
                    (line.account_code, center, "debit")
                ] += line.debit

            if line.credit:
                actual_amounts[
                    (line.account_code, center, "credit")
                ] += line.credit

        keys = set(expected_amounts) | set(actual_amounts)

        for key in keys:
            difference = abs(
                expected_amounts[key] - actual_amounts[key]
            )
            largest_difference = max(largest_difference, difference)

        comparison = compare_with_posted(db, run.run_id)
        if comparison["matches_posted"] is not True:
            all_match = False

    return {
        "posted": posted_count,
        "not_posted": not_posted_count,
        "all_match": all_match,
        "largest_difference": largest_difference,
    }
