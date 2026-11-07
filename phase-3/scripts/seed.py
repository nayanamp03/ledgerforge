"""ONE command that loads the whole company (Task 3 / LF-03).

    python -m scripts.seed
    python -m scripts.seed --engine-payroll     # the payroll engine posts all 18 payroll runs to the ledger itself (Task 9)

Safe to run again and again (idempotent): in ONE transaction it clears every table (children
first) and reloads it from the CSV files (parents first). If anything fails, the transaction is
rolled back, so you never get a half-loaded database.

Needs the tables to exist first:  alembic upgrade head
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pandas as pd
from sqlalchemy import Date, Integer, Numeric, bindparam, delete, func, insert, select, text, update

from app.config import settings
from app.database import SessionLocal
from app.models import (
    Account,
    Client,
    Invoice,
    InvoiceItem,
    InvoicePayment,
    JournalEntry,
    JournalLine,
    Attendance,
    Department,
    Employee,
    EmployeeAssignment,
    Holiday,
    LeaveBalance,
    LeaveRequest,
    LeaveType,
    PayrollAdjustment,
    PayrollItem,
    PayrollRun,
    Role,
    SalaryComponent,
    SalaryRevision,
    SalaryStructure,
    StatutoryRate,
    TaxParameter,
    TaxSlab,
    Vendor,
    Expense,
)
from app.services.salary import find_salary_date_problems

# Parents before children. (Role needs Department, Employee needs Department + Role, ...)
# LOAD_ORDER = [
#     (Department, "departments"),
#     (Role, "roles"),
#     (Employee, "employees"),
#     (EmployeeAssignment, "employee_assignments"),
#     (SalaryComponent, "salary_components"),
#     (SalaryRevision, "salary_revisions"),
#     (SalaryStructure, "salary_structures"),
# ]
LOAD_ORDER = [
    (Department, "departments"),
    (Role, "roles"),
    (Employee, "employees"),
    (EmployeeAssignment, "employee_assignments"),
    (SalaryComponent, "salary_components"),
    (SalaryRevision, "salary_revisions"),
    (SalaryStructure, "salary_structures"),
    (LeaveType, "leave_types"),
    (Holiday, "holidays"),
    (LeaveRequest, "leave_requests"),
    (LeaveBalance, "leave_balances"),
    (Attendance, "attendance"),  # biggest table (150,000+ rows)
    (StatutoryRate, "statutory_rates"),
    (TaxSlab, "tax_slabs"),
    (TaxParameter, "tax_parameters"),
    (PayrollRun, "payroll_runs"),
    (PayrollItem, "payroll_items"),  # the official answer key
    (PayrollAdjustment, "payroll_items"),  # same CSV: the inputs (bonus, other deductions) the engine cannot calculate
    (Account, "chart_of_accounts"),  # parents before children (the CSV is already in that order)
    (JournalEntry, "journal_entries"),
    (JournalLine, "journal_lines"),
    (Vendor, "vendors"),
    (Client, "clients"),
    (Invoice, "invoices"),
    (InvoiceItem, "invoice_items"),
    (InvoicePayment, "invoice_payments"),
    (Expense, "expenses"),
]
# These need data files that may not be in data/ yet. A missing optional file is skipped (and says so);
# a missing required file is still an error. A child table is skipped when its parent table is.
OPTIONAL = {"invoices", "invoice_items", "invoice_payments", "journal_entries", "journal_lines"}
PARENT_OF = {"invoice_items": "invoices", "invoice_payments": "invoices", "journal_lines": "journal_entries", "expenses": "journal_entries"}
CHUNK = 2000


def available_tables(data_dir=None) -> list[tuple]:
    """The (model, csv name) pairs that will be loaded from this folder, in loading order."""
    data_dir = Path(data_dir or settings.data_dir)
    present = []
    for model, name in LOAD_ORDER:
        if (data_dir / f"{name}.csv").exists():
            present.append((model, name))
        elif name not in OPTIONAL:
            raise FileNotFoundError(f"{name}.csv is missing from {data_dir}")
    have = {name for _, name in present}
    return [(m, n) for m, n in present if PARENT_OF.get(n, n) in have]




def _clean(table: str, column: str, value: str) -> str:
    """Small fixes for known quirks of the CSV files."""
    if column in ("parent_code", "primary_service_line", "service_line_account", "revenue_account", "account_code") and value.endswith(".0"):
        return value[:-2]  # account codes arrive as "1000.0" in some columns; they are codes, not numbers
    return value


def _coerce(value: str, column):
    """CSV text -> the right Python type for a column. Empty text becomes None (NULL)."""
    value = value.strip()
    if value == "":
        return None
    if isinstance(column.type, Date):
        return date.fromisoformat(value)
    if isinstance(column.type, Numeric):
        return Decimal(value)  # Decimal from TEXT: exact, never goes through float
    if isinstance(column.type, Integer):
        return int(Decimal(value))
    return value


def _default_for(column):
    """A column missing from the CSV gets its Python-side default (for example the start date of a dated tax rule), else NULL."""
    default = column.default
    return default.arg if default is not None and not callable(default.arg) else None


def read_table(model, name: str, data_dir: Path) -> list[dict]:
    # dtype=str + keep_default_na=False: pandas must not guess types or turn "NA" into NaN.
    df = pd.read_csv(data_dir / f"{name}.csv", dtype=str, keep_default_na=False)
    columns = {c.name: c for c in model.__table__.columns}
    # a column the CSV does not have is fine when the table allows it to be empty (our own extra columns)
    missing = {c for c in columns if c not in df.columns and not columns[c].nullable and columns[c].default is None and columns[c].server_default is None}
    if missing:
        raise ValueError(f"{name}.csv is missing columns: {sorted(missing)}")
    table = model.__tablename__
    return [
        {col: (_coerce(_clean(table, col, row[col].strip()), columns[col]) if col in df.columns else _default_for(columns[col])) for col in columns}
        for row in df.to_dict("records")
    ]


def _insert(db, model, rows: list[dict]) -> None:
    for i in range(0, len(rows), CHUNK):
        db.execute(insert(model), rows[i : i + CHUNK])


def integrity_checks(db) -> list[tuple[str, bool, str]]:
    """Small checks on the loaded database (the full dataset checks live in verify_ledgerforge.py)."""
    out = []
    n = db.scalar(select(func.count()).select_from(Employee).where(Employee.manager_id == Employee.employee_id))
    out.append(("Nobody is their own manager", n == 0, f"self-managed employees={n}"))

    n = db.scalar(select(func.count()).select_from(Employee).where(Employee.manager_id.is_(None)))
    out.append(("Exactly one top person has no manager", n == 1, f"employees without manager={n}"))

    n = db.scalar(
        text(
            "SELECT COUNT(*) FROM employees e WHERE e.exit_date IS NULL AND "
            "(SELECT COUNT(*) FROM employee_assignments a WHERE a.employee_id=e.employee_id AND a.effective_to IS NULL) <> 1"
        )
    )
    out.append(("Every current employee has exactly one open assignment", n == 0, f"violations={n}"))

    problems = find_salary_date_problems(db)
    out.append(("Salary periods have no gaps or overlaps", not problems, f"problem employees={len(problems)}"))
    return out


def run(data_dir: str | Path | None = None, verbose: bool = True, engine_payroll: bool = False) -> dict[str, int]:
    """Load everything. With engine_payroll=True the 18 payroll entries of the official ledger are NOT loaded;
    instead the payroll ENGINE posts every run itself (Task 9: your own first payroll postings)."""
    data_dir = Path(data_dir or settings.data_dir)
    tables = available_tables(data_dir)
    loaded: dict[str, list[dict]] = {model.__tablename__: read_table(model, name, data_dir) for model, name in tables}

    if engine_payroll:
        if "journal_entries" not in loaded:
            raise RuntimeError("--engine-payroll needs journal_entries.csv and journal_lines.csv in the data folder")
        payroll_entry_ids = {r["entry_id"] for r in loaded["journal_entries"] if r["source_type"] == "PAYROLL_RUN"}
        loaded["journal_entries"] = [r for r in loaded["journal_entries"] if r["entry_id"] not in payroll_entry_ids]
        loaded["journal_lines"] = [r for r in loaded["journal_lines"] if r["entry_id"] not in payroll_entry_ids]
        for r in loaded["payroll_runs"]:
            r["journal_entry_id"] = None  # not posted yet: the engine will post it

    with SessionLocal.begin() as db:  # one transaction: commit at the end, rollback on any error
        for model, _ in reversed(LOAD_ORDER):  # clear children first
            db.execute(delete(model))

        for model, _csv in tables:  # load parents first
            rows = loaded[model.__tablename__]
            if model is Employee:
                # employees.manager_id points at another employee who may come LATER in the file.
                # So: insert everyone without a manager, then fill the managers in.
                _insert(db, model, [{**r, "manager_id": None} for r in rows])
                links = [{"employee_id": r["employee_id"], "manager_id": r["manager_id"]} for r in rows if r["manager_id"]]
                if links:
                    db.execute(update(Employee), links)
            else:
                _insert(db, model, rows)

        counts = {model.__tablename__: db.scalar(select(func.count()).select_from(model)) for model, _csv in LOAD_ORDER}
        expected = {table: len(rows) for table, rows in loaded.items()}
        wrong = {n: (expected[n], counts[n]) for n in expected if counts[n] != expected[n]}
        if verbose:
            print(f"{'table':<24}{'csv rows':>10}{'db rows':>10}  status")
            for model, _csv in LOAD_ORDER:
                name = model.__tablename__
                if name not in expected:
                    print(f"{name:<24}{'-':>10}{counts[name]:>10}  skipped (no CSV file in data/)")
                else:
                    print(f"{name:<24}{expected[name]:>10}{counts[name]:>10}  {'OK' if name not in wrong else 'MISMATCH'}")
        if wrong:
            raise RuntimeError(f"Row counts do not match the CSV files: {wrong}")  # -> rollback

        if engine_payroll:
            from app.models import PayrollRun
            from app.services.payroll_posting import post_payroll_run

            runs = db.scalars(select(PayrollRun).order_by(PayrollRun.run_id)).all()
            for run_row in runs:
                post_payroll_run(db, run_row.run_id, "ENGINE")
            db.flush()
            counts = {model.__tablename__: db.scalar(select(func.count()).select_from(model)) for model, _csv in LOAD_ORDER}
            if verbose:
                print(f"\nThe payroll engine posted {len(runs)} payroll runs to the ledger (journal_entries now {counts['journal_entries']}).")

        results = integrity_checks(db)
        if verbose:
            print()
            for name, ok, detail in results:
                print(("PASS  " if ok else "FAIL  ") + name + "  -  " + detail)
        if not all(ok for _, ok, _ in results):
            raise RuntimeError("Integrity checks failed; nothing was saved.")

    if verbose:
        print("\nSeed complete.")
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Load the company data from the CSV files (safe to run again).")
    parser.add_argument("--data-dir", default=None, help="folder with the CSV files (default: DATA_DIR from .env)")
    parser.add_argument("--engine-payroll", action="store_true",
                        help="do not load the official payroll ledger entries; let the payroll engine post all 18 runs itself")
    args = parser.parse_args()
    try:
        run(data_dir=args.data_dir, engine_payroll=args.engine_payroll)
    except Exception as exc:  # show a short message instead of a wall of traceback
        print(f"Seed FAILED, nothing was saved: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
