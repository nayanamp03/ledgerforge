"""Post a payroll run into the ledger (Task 9 / LF-09, step 5).

The figures come from YOUR payroll engine (never from the official answer key), so the books and the payslips
always agree. One entry per run, dated the last day of the pay period:

    DEBIT  (cost of the employer, charged to each employee's department, as cost-centre lines)
        5001 Salaries & Wages        earned fixed pay
        5002 Overtime Expense        overtime pay
        5003 Incentives & Bonus      variable pay
        5004 Employer PF Contribution
        5005 Employer ESI Contribution
    CREDIT  (what the company now owes, or has recovered)
        2100 Salaries Payable        net pay (the employees' take-home, paid later)
        2110 PF Payable              employee PF + employer PF
        2120 ESI Payable             employee ESI + employer ESI
        2130 TDS on Salary Payable   income tax withheld
        2140 Professional Tax Payable
        1300 Employee Advances & Loans   loan recoveries taken from pay (other deductions)

It balances by arithmetic: gross + employer PF + employer ESI on the debit side equals
net + (PF + ESI + tds + pt + other deductions withheld) + employer PF + employer ESI on the credit side.
Posting twice is refused. Like the other services, these functions only flush; the caller commits.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..errors import BusinessRuleError
from ..models import ChartAccount, EmployeeAssignment, JournalEntry, JournalLine, PayrollRun
from . import ledger
from .payroll import PayrollResult, calculate_employee_month
from .payroll_run import _valid_on, financial_year_of, gather_inputs, get_run, load_rules

ZERO = Decimal("0.00")

# PayrollResult field -> expense account (employer cost, by department)
EXPENSE_ACCOUNTS = {"earned_fixed_pay": 5001, "overtime_pay": 5002, "variable_pay": 5003, "pf_employer": 5004, "esi_employer": 5005}
SALARIES_PAYABLE, PF_PAYABLE, ESI_PAYABLE, TDS_PAYABLE, PT_PAYABLE, LOANS = 2100, 2110, 2120, 2130, 2140, 1300
CREDIT_ORDER = [SALARIES_PAYABLE, PF_PAYABLE, ESI_PAYABLE, TDS_PAYABLE, PT_PAYABLE, LOANS]  # the order the credit lines are written
LIABILITY_TEXT = {  # the wording used on these lines in the books
    SALARIES_PAYABLE: "Net salaries payable", PF_PAYABLE: "PF payable (employee + employer)", ESI_PAYABLE: "ESI payable (employee + employer)",
    TDS_PAYABLE: "TDS on salary payable", PT_PAYABLE: "Professional tax payable", LOANS: "Recovery of employee advances",
}


def calculate_with_departments(db: Session, run: PayrollRun) -> list[tuple[str, PayrollResult]]:
    """[(department_id, result)] for everyone paid in the run. The department is the one the person belonged to on
    the LAST day they worked in the period (the period end, or their exit date if they left earlier). A person
    transferred mid-month is therefore charged to the new department for that whole month, as in the official books
    (this rule matches the department of all 7,340 official payroll rows)."""
    rates, tax = load_rules(db, financial_year_of(run.period_start))
    triples = gather_inputs(db, run)
    assignments: dict[str, list[EmployeeAssignment]] = defaultdict(list)
    ids = [emp.employee_id for emp, _, _ in triples]
    if ids:
        for row in db.scalars(
            select(EmployeeAssignment).where(
                EmployeeAssignment.employee_id.in_(ids), EmployeeAssignment.effective_from <= run.period_end,
                (EmployeeAssignment.effective_to.is_(None)) | (EmployeeAssignment.effective_to >= run.period_start),
            )
        ):
            assignments[row.employee_id].append(row)
    out = []
    for emp, inp, _role in triples:
        last_day = min(run.period_end, emp.exit_date) if emp.exit_date else run.period_end
        rows = [a for a in assignments[emp.employee_id] if _valid_on(a, last_day)]
        out.append((rows[0].department_id if rows else emp.department_id, calculate_employee_month(inp, rates, tax)))
    return out


def build_lines(db: Session, results: list[tuple[str, PayrollResult]]) -> list[ledger.LineIn]:
    """Turn employee results into journal lines: debits per department and account, one credit line per liability."""
    names = {a.account_code: a.account_name for a in db.scalars(select(ChartAccount))}
    cost: dict[str, dict[int, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    owed: dict[int, Decimal] = defaultdict(Decimal)
    for dept, r in results:
        for field, account in EXPENSE_ACCOUNTS.items():
            cost[dept][account] += getattr(r, field)
        owed[SALARIES_PAYABLE] += r.net_pay
        owed[PF_PAYABLE] += r.pf_employee + r.pf_employer
        owed[ESI_PAYABLE] += r.esi_employee + r.esi_employer
        owed[TDS_PAYABLE] += r.tds
        owed[PT_PAYABLE] += r.professional_tax
        owed[LOANS] += r.other_deductions
    lines = [
        ledger.LineIn(account, debit=amount, cost_center_department_id=dept, description=f"{names[account]} - {dept}")
        for dept in sorted(cost)
        for account, amount in sorted(cost[dept].items())
        if amount
    ]
    lines += [ledger.LineIn(account, credit=amount, description=LIABILITY_TEXT[account]) for account, amount in sorted(owed.items(), key=lambda kv: CREDIT_ORDER.index(kv[0])) if amount]
    return lines


def find_entry_for_run(db: Session, run: PayrollRun) -> JournalEntry | None:
    """The ledger entry that records this run: the one the run points to, else the PAYROLL_RUN entry with its id."""
    if run.journal_entry_id:
        entry = db.get(JournalEntry, run.journal_entry_id)
        if entry is not None:
            return entry
    return db.scalar(select(JournalEntry).where(JournalEntry.source_type == "PAYROLL_RUN", JournalEntry.source_id == run.run_id))


def post_payroll_run(db: Session, run_id: str, created_by: str | None = None, created_at: datetime | None = None) -> JournalEntry:
    """Calculate the run with the engine and post it. Refused if the run is already in the ledger. Does NOT commit.
    created_by defaults to the user who ran payroll (run_by)."""
    run = get_run(db, run_id)
    created_by = created_by or run.run_by or "U-0099"
    existing = find_entry_for_run(db, run)
    if existing is not None:
        raise BusinessRuleError(f"{run_id} is already posted as {existing.entry_id}; a posted run is corrected by a reversal", 409)
    results = calculate_with_departments(db, run)
    if not results:
        raise BusinessRuleError(f"{run_id} has nobody to pay", 422)
    entry = ledger.create_journal_entry(
        db, build_lines(db, results), run.period_end,
        f"Payroll posting {run_id}", "PAYROLL_RUN", run_id, created_by, created_at=created_at,
    )
    run.journal_entry_id = entry.entry_id  # the run now points at the entry that exists
    db.flush()
    return entry


def _entry_totals(db: Session, entry_id: str) -> tuple[Decimal, Decimal]:
    """(employer cost = debits to 5001-5005, net pay = credit to 2100) booked in one entry."""
    cost = db.scalar(select(func.coalesce(func.sum(JournalLine.debit), 0)).where(JournalLine.entry_id == entry_id, JournalLine.account_code.between(5001, 5005)))
    net = db.scalar(select(func.coalesce(func.sum(JournalLine.credit), 0)).where(JournalLine.entry_id == entry_id, JournalLine.account_code == SALARIES_PAYABLE))
    return Decimal(cost).quantize(ZERO), Decimal(net).quantize(ZERO)


def reconcile_payroll(db: Session) -> dict:
    """Check 2: for every payroll run, what the books say against what payroll says. Differences should be 0.00."""
    rows, largest = [], ZERO
    for run in db.scalars(select(PayrollRun).order_by(PayrollRun.period_start)):
        entry = find_entry_for_run(db, run)
        row = {
            "run_id": run.run_id, "posting_period": f"{run.period_start:%Y-%m}", "entry_id": entry.entry_id if entry else None,
            "payroll_employer_cost": run.total_employer_cost, "ledger_employer_cost": None, "cost_difference": None,
            "payroll_net": run.total_net, "ledger_net": None, "net_difference": None, "status": "NOT POSTED",
        }
        if entry is not None:
            cost, net = _entry_totals(db, entry.entry_id)
            row.update(ledger_employer_cost=cost, cost_difference=cost - run.total_employer_cost, ledger_net=net, net_difference=net - run.total_net)
            row["status"] = "OK" if row["cost_difference"] == 0 and row["net_difference"] == 0 else "DIFFERENT"
            largest = max(largest, abs(row["cost_difference"]), abs(row["net_difference"]))
        rows.append(row)
    posted = [r for r in rows if r["status"] != "NOT POSTED"]
    return {"runs": rows, "posted": len(posted), "not_posted": len(rows) - len(posted), "largest_difference": largest,
            "all_match": bool(posted) and all(r["status"] == "OK" for r in posted)}
