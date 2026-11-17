"""Task 18: time the 18-month payroll and the slowest queries, show EXPLAIN, write a before/after table.

    python -m scripts.perf_report                 # prints a table (run before AND after adding indexes)
    python -m scripts.perf_report --json out.json # also save the numbers

Works on SQLite (EXPLAIN QUERY PLAN) and PostgreSQL (EXPLAIN ANALYZE)."""
from __future__ import annotations

import argparse
import json
import statistics
import time

from sqlalchemy import text

from app.database import SessionLocal, engine
from app.models import PayrollRun
from app.services import payroll_run

QUERIES = {
    "Q1 employee search (name/e-mail contains 'sha')":
        "SELECT employee_id, full_name FROM employees WHERE (full_name LIKE '%sha%' OR work_email LIKE '%sha%') ORDER BY employee_id LIMIT 20",
    "Q2 attendance of one employee, one month":
        "SELECT * FROM attendance WHERE employee_id='EMP-0100' AND attendance_date BETWEEN '2025-09-01' AND '2025-09-30'",
    "Q3 trial balance (sum of every journal line by account)":
        "SELECT l.account_code, SUM(l.debit), SUM(l.credit) FROM journal_lines l JOIN journal_entries e ON e.entry_id=l.entry_id WHERE e.status='POSTED' GROUP BY l.account_code",
    "Q4 payroll rows of one month":
        "SELECT * FROM payroll_items WHERE run_id='PR-2025-09' ORDER BY employee_id",
    "Q5 ledger lines of one account in a date range":
        "SELECT e.entry_date, l.debit, l.credit FROM journal_lines l JOIN journal_entries e ON e.entry_id=l.entry_id WHERE l.account_code='1100' AND e.entry_date BETWEEN '2025-04-01' AND '2025-09-30' ORDER BY e.entry_date",
    "Q6 open invoices of one client":
        "SELECT * FROM invoices WHERE client_id='CL-001' AND status IN ('SENT','OVERDUE','PARTIALLY_PAID')",
    "Q7 who worked in a department on a date":
        "SELECT e.employee_id FROM employees e JOIN employee_assignments a ON a.employee_id=e.employee_id WHERE a.department_id='D03' AND a.effective_from<='2025-09-30' AND (a.effective_to IS NULL OR a.effective_to>='2025-09-30')",
    "Q8 expenses of one vendor, newest first":
        "SELECT * FROM expenses WHERE vendor_id='V-001' ORDER BY expense_date DESC",
}


def timed(fn, repeat: int = 5) -> float:
    fn()  # warm-up
    samples = []
    for _ in range(repeat):
        t = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - t) * 1000)
    return statistics.median(samples)


def explain(db, sql: str) -> str:
    if engine.dialect.name == "sqlite":
        rows = db.execute(text("EXPLAIN QUERY PLAN " + sql)).all()
        return "; ".join(r[3] for r in rows)
    rows = db.execute(text("EXPLAIN (ANALYZE, BUFFERS) " + sql)).all()
    return " | ".join(r[0].strip() for r in rows[:4])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--no-payroll", action="store_true", help="skip the 18-month payroll timing")
    args = ap.parse_args()
    out = {"database": engine.dialect.name, "queries": {}}
    with SessionLocal() as db:
        if not args.no_payroll:
            ids = [r for (r,) in db.execute(text("SELECT run_id FROM payroll_runs ORDER BY run_id"))]
            t = time.perf_counter()
            employee_months = sum(len(payroll_run.calculate_run(db, r)) for r in ids)
            out["payroll_18_months_seconds"] = round(time.perf_counter() - t, 2)
            out["payroll_employee_months"] = employee_months
            print(f"18-month payroll: {out['payroll_18_months_seconds']} s for {employee_months} employee-months")
        for name, sql in QUERIES.items():
            ms = timed(lambda: db.execute(text(sql)).all())
            out["queries"][name] = {"median_ms": round(ms, 2), "plan": explain(db, sql)}
    print(f"\n{'Query':<62}{'median ms':>10}")
    for name, v in sorted(out["queries"].items(), key=lambda kv: -kv[1]["median_ms"]):
        print(f"{name:<62}{v['median_ms']:>10}\n    plan: {v['plan']}")
    if args.json:
        with open(args.json, "w") as fh:
            json.dump(out, fh, indent=2)


if __name__ == "__main__":
    main()
