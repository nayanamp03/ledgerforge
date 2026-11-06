"""Task 14: monthly PF, ESI and TDS reports, and the proof that their totals equal the payroll.

The reports read the STORED payroll of a run (payroll_items): what was actually paid, so a later change of a tax rule
cannot change a past report. reconcile() then checks every total three ways:
  1. the report total (built row by row in Python),
  2. a separate SQL SUM over payroll_items,
  3. the amount credited to the matching payable account in the run's ledger entry
     (PF payable 2110 = employee + employer PF, ESI payable 2120 = employee + employer ESI, TDS payable 2130, professional tax 2140).
"""
from __future__ import annotations

import csv
import io
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..errors import BusinessRuleError, not_found
from ..models import Employee, JournalLine, PayrollItem, PayrollRun, StatutoryRate

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
KINDS = ("pf", "esi", "tds")
LEDGER_ACCOUNT = {"pf": "2110", "esi": "2120", "tds": "2130", "pt": "2140"}


def _m(x) -> Decimal:
    return Decimal(str(x or 0)).quantize(CENT, rounding=ROUND_HALF_UP)


def _run(db: Session, run_id: str) -> PayrollRun:
    run = db.get(PayrollRun, run_id)
    if run is None:
        raise not_found(f"Payroll run {run_id}")
    return run


def _items(db: Session, run_id: str):
    stmt = (select(PayrollItem, Employee.full_name).join(Employee, Employee.employee_id == PayrollItem.employee_id)
            .where(PayrollItem.run_id == run_id).order_by(PayrollItem.employee_id))
    return db.execute(stmt).all()


def _header(run: PayrollRun, kind: str) -> dict:
    return {"report": kind.upper(), "run_id": run.run_id, "period_start": run.period_start, "period_end": run.period_end, "run_status": run.status}


def pf_report(db: Session, run_id: str) -> dict:
    run = _run(db, run_id)
    ceiling = db.scalar(select(StatutoryRate.value).where(StatutoryRate.parameter == "PF_WAGE_CEILING"))
    ceiling = Decimal(str(ceiling))
    rows = []
    for it, name in _items(db, run_id):
        if it.pf_employee == 0 and it.pf_employer == 0:
            continue
        rows.append({"employee_id": it.employee_id, "employee_name": name, "basic_earned": _m(it.basic), "pf_wage": min(_m(it.basic), _m(ceiling)),
                     "employee_share": _m(it.pf_employee), "employer_share": _m(it.pf_employer), "total": _m(it.pf_employee) + _m(it.pf_employer)})
    totals = {k: sum((r[k] for r in rows), ZERO) for k in ("pf_wage", "employee_share", "employer_share", "total")}
    return {**_header(run, "pf"), "employees": len(rows), "rows": rows, "totals": totals}


def esi_report(db: Session, run_id: str) -> dict:
    run = _run(db, run_id)
    rows = []
    for it, name in _items(db, run_id):
        if it.esi_employee == 0 and it.esi_employer == 0:
            continue
        rows.append({"employee_id": it.employee_id, "employee_name": name, "gross_pay": _m(it.gross_pay),
                     "employee_share": _m(it.esi_employee), "employer_share": _m(it.esi_employer), "total": _m(it.esi_employee) + _m(it.esi_employer)})
    totals = {k: sum((r[k] for r in rows), ZERO) for k in ("gross_pay", "employee_share", "employer_share", "total")}
    return {**_header(run, "esi"), "employees": len(rows), "rows": rows, "totals": totals}


def tds_report(db: Session, run_id: str) -> dict:
    run = _run(db, run_id)
    rows = []
    for it, name in _items(db, run_id):
        if it.tds == 0:
            continue
        rows.append({"employee_id": it.employee_id, "employee_name": name, "gross_pay": _m(it.gross_pay), "variable_pay": _m(it.variable_pay),
                     "tds": _m(it.tds)})
    totals = {k: sum((r[k] for r in rows), ZERO) for k in ("gross_pay", "variable_pay", "tds")}
    return {**_header(run, "tds"), "employees": len(rows), "rows": rows, "totals": totals}


BUILDERS = {"pf": pf_report, "esi": esi_report, "tds": tds_report}


def build(db: Session, kind: str, run_id: str) -> dict:
    if kind not in BUILDERS:
        raise BusinessRuleError(f"Unknown report '{kind}'. Use one of: {', '.join(KINDS)}", 404)
    return BUILDERS[kind](db, run_id)


def to_csv(report: dict) -> str:
    out = io.StringIO()
    rows = report["rows"]
    cols = list(rows[0]) if rows else ["employee_id", "employee_name"]
    w = csv.writer(out)
    w.writerow(cols)
    for r in rows:
        w.writerow([str(r[c]) for c in cols])
    w.writerow(["TOTAL", f"{report['employees']} employees"] + [str(report["totals"].get(c, "")) for c in cols[2:]])
    return out.getvalue()


def _sql_sum(db: Session, run_id: str, column) -> Decimal:
    return _m(db.scalar(select(func.sum(column)).where(PayrollItem.run_id == run_id)))


def _ledger_credit(db: Session, entry_id: str | None, account: str) -> Decimal | None:
    if not entry_id:
        return None
    total = db.scalar(select(func.sum(JournalLine.credit - JournalLine.debit)).where(JournalLine.entry_id == entry_id, JournalLine.account_code == account))
    return _m(total)


def reconcile(db: Session, run_id: str) -> dict:
    """Report total vs payroll_items SUM vs ledger, for PF, ESI, TDS and professional tax."""
    run = _run(db, run_id)
    pf, esi, tds = pf_report(db, run_id), esi_report(db, run_id), tds_report(db, run_id)
    specs = [
        ("PF (employee + employer)", pf["totals"]["total"], _sql_sum(db, run_id, PayrollItem.pf_employee) + _sql_sum(db, run_id, PayrollItem.pf_employer), "pf"),
        ("ESI (employee + employer)", esi["totals"]["total"], _sql_sum(db, run_id, PayrollItem.esi_employee) + _sql_sum(db, run_id, PayrollItem.esi_employer), "esi"),
        ("TDS", tds["totals"]["tds"], _sql_sum(db, run_id, PayrollItem.tds), "tds"),
        ("Professional tax", None, _sql_sum(db, run_id, PayrollItem.professional_tax), "pt"),
    ]
    checks = []
    for name, report_total, payroll_sum, key in specs:
        ledger = _ledger_credit(db, run.journal_entry_id, LEDGER_ACCOUNT[key])
        ok = (report_total is None or report_total == payroll_sum) and (ledger is None or ledger == payroll_sum)
        checks.append({"check": name, "report_total": report_total, "payroll_sum": payroll_sum, "ledger_amount": ledger,
                       "ledger_account": LEDGER_ACCOUNT[key], "ok": ok})
    employer = _sql_sum(db, run_id, PayrollItem.pf_employer) + _sql_sum(db, run_id, PayrollItem.esi_employer)
    header = _m(run.total_employer_contributions)
    checks.append({"check": "Employer contributions vs run header", "report_total": pf["totals"]["employer_share"] + esi["totals"]["employer_share"],
                   "payroll_sum": employer, "ledger_amount": header, "ledger_account": "payroll_runs", "ok": employer == header
                   and pf["totals"]["employer_share"] + esi["totals"]["employer_share"] == employer})
    return {"run_id": run_id, "period_end": run.period_end, "ledger_entry_id": run.journal_entry_id, "all_ok": all(c["ok"] for c in checks), "checks": checks}


def reconcile_all(db: Session) -> dict:
    # a DRAFT run has no payroll rows and no ledger entry yet: nothing to reconcile
    results = [reconcile(db, r) for r in db.scalars(select(PayrollRun.run_id).where(PayrollRun.status != "DRAFT").order_by(PayrollRun.run_id))]
    return {"runs": len(results), "all_ok": all(r["all_ok"] for r in results), "failing_runs": [r["run_id"] for r in results if not r["all_ok"]], "results": results}
