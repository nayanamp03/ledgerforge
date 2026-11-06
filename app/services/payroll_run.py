"""Gathers the inputs for a payroll run from the database and runs the engine (Task 7 / LF-07).

The engine itself (app/services/payroll.py) knows nothing about the database. This module is the bridge:
it uses the Task 5 salary structures, the Task 6 attendance summary rules and the approved adjustments.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..errors import BusinessRuleError, not_found
from ..models import (
    Attendance,
    Employee,
    EmployeeAssignment,
    PayrollAdjustment,
    PayrollRun,
    Role,
    SalaryStructure,
    StatutoryRate,
    TaxParameter,
    TaxSlab,
)
from .attendance import summarize
from .payroll import COMPONENT_ORDER, PayrollInput, PayrollResult, Rates, Slab, TaxRules, calculate_employee_month

ZERO = Decimal("0")


def financial_year_of(day: date) -> str:
    """1 Apr 2025 to 31 Mar 2026 -> 'FY2025-26'."""
    start = day.year if day.month >= 4 else day.year - 1
    return f"FY{start}-{str(start + 1)[2:]}"


def load_rules(db: Session, financial_year: str, on: date | None = None, regime: str = "NEW") -> tuple[Rates, TaxRules]:
    """Read the rule books from the database. Nothing is hard-coded: Task 14.

    `on` is the date the rules must be in force (a payroll run uses its period end). Slabs and tax parameters are dated:
    the version used is the one with the latest effective_from that is on or before `on`, so a rule changed later never
    changes the result of an earlier month. Without `on` the newest version is used."""
    rates = Rates.from_mapping({r.parameter: r.value for r in db.scalars(select(StatutoryRate))})

    set_stmt = select(func.max(TaxSlab.effective_from)).where(TaxSlab.financial_year == financial_year, TaxSlab.regime == regime)
    if on is not None:
        set_stmt = set_stmt.where(TaxSlab.effective_from <= on)
    version = db.scalar(set_stmt)
    if version is None:
        raise BusinessRuleError(f"No tax slabs for {financial_year}" + (f" in force on {on}" if on else ""), 422)
    slabs = db.scalars(
        select(TaxSlab).where(TaxSlab.financial_year == financial_year, TaxSlab.regime == regime, TaxSlab.effective_from == version)
        .order_by(TaxSlab.income_from)
    ).all()

    params: dict[str, Decimal] = {}
    for p in db.scalars(select(TaxParameter).order_by(TaxParameter.effective_from)):  # oldest first, so the newest in force wins
        if on is None or p.effective_from <= on:
            params[p.parameter] = p.value
    missing = {"standard_deduction", "rebate_threshold_taxable", "health_education_cess_percent"} - set(params)
    if missing:
        raise BusinessRuleError(f"Tax parameters missing: {sorted(missing)}", 422)
    tax = TaxRules(
        slabs=tuple(Slab(s.income_from, s.income_to, s.rate_percent) for s in slabs),
        standard_deduction=params["standard_deduction"],
        rebate_threshold=params["rebate_threshold_taxable"],
        cess_percent=params["health_education_cess_percent"],
    )
    return rates, tax


def _valid_on(row, day: date) -> bool:
    return row.effective_from <= day and (row.effective_to is None or row.effective_to >= day)


def gather_inputs(db: Session, run: PayrollRun, employee_ids: list[str] | None = None) -> list[tuple[Employee, PayrollInput, str, str]]:
    """One PayrollInput per employee who worked in the run's period. Returns (employee, input, role_id, department_id)."""
    start, end = run.period_start, run.period_end
    stmt = select(Employee).where(Employee.hire_date <= end, (Employee.exit_date.is_(None)) | (Employee.exit_date >= start))
    if employee_ids is not None:
        stmt = stmt.where(Employee.employee_id.in_(employee_ids))
    employees = db.scalars(stmt.order_by(Employee.employee_id)).all()
    ids = [e.employee_id for e in employees]
    if not ids:
        return []

    attendance: dict[str, list[Attendance]] = defaultdict(list)
    for row in db.scalars(select(Attendance).where(Attendance.attendance_date.between(start, end), Attendance.employee_id.in_(ids))):
        attendance[row.employee_id].append(row)

    structures: dict[str, list[SalaryStructure]] = defaultdict(list)
    for row in db.scalars(
        select(SalaryStructure).where(
            SalaryStructure.employee_id.in_(ids), SalaryStructure.effective_from <= end,
            (SalaryStructure.effective_to.is_(None)) | (SalaryStructure.effective_to >= start),
        )
    ):
        structures[row.employee_id].append(row)

    assignments: dict[str, list[EmployeeAssignment]] = defaultdict(list)
    for row in db.scalars(
        select(EmployeeAssignment).where(
            EmployeeAssignment.employee_id.in_(ids), EmployeeAssignment.effective_from <= end,
            (EmployeeAssignment.effective_to.is_(None)) | (EmployeeAssignment.effective_to >= start),
        )
    ):
        assignments[row.employee_id].append(row)

    adjustments = {a.employee_id: a for a in db.scalars(select(PayrollAdjustment).where(PayrollAdjustment.run_id == run.run_id))}
    eligible_roles = {r.role_id for r in db.scalars(select(Role).where(Role.overtime_eligible == "Y"))}

    out = []
    for emp in employees:
        first = max(start, emp.hire_date)
        last = end if emp.exit_date is None else min(end, emp.exit_date)
        days_employed = (last - first).days + 1
        anchor = first  # the pay structure and role that applied on the first day he or she worked this month
        comps = {r.component_id: r.monthly_amount for r in structures[emp.employee_id] if _valid_on(r, anchor) and r.component_id in COMPONENT_ORDER}
        if not comps:
            raise BusinessRuleError(f"{emp.employee_id} has no salary structure on {anchor}", 422)
        # the role and department (cost centre) are the ones in force on the LAST day the person worked in the month
        role_rows = [a for a in assignments[emp.employee_id] if _valid_on(a, last)]
        role_id = role_rows[0].role_id if role_rows else emp.role_id
        department_id = role_rows[0].department_id if role_rows else emp.department_id  # the cost centre
        summary = summarize(attendance.get(emp.employee_id, []))
        adj = adjustments.get(emp.employee_id)
        out.append(
            (
                emp,
                PayrollInput(
                    employee_id=emp.employee_id, period_start=start, period_end=end, days_employed=days_employed,
                    lop_days=summary["lop_days"], components=comps, overtime_hours_logged=summary["overtime_hours"],
                    overtime_eligible=role_id in eligible_roles,
                    variable_pay=adj.variable_pay if adj else ZERO, other_deductions=adj.other_deductions if adj else ZERO,
                    statutory_applicable=emp.pf_applicable == "Y",
                ),
                role_id,
                department_id,
            )
        )
    return out


def get_run(db: Session, run_id: str) -> PayrollRun:
    run = db.get(PayrollRun, run_id)
    if run is None:
        raise not_found(f"Payroll run {run_id}")
    return run


def calculate_run(db: Session, run_id: str, employee_ids: list[str] | None = None) -> list[tuple[str, PayrollResult]]:
    """Run the engine for every employee of a run. Returns [(role_id, result), ...]."""
    run = get_run(db, run_id)
    rates, tax = load_rules(db, financial_year_of(run.period_start), run.period_end)
    return [(role_id, calculate_employee_month(inp, rates, tax)) for _emp, inp, role_id, _dept in gather_inputs(db, run, employee_ids)]


def calculate_run_by_department(db: Session, run_id: str) -> list[tuple[str, PayrollResult]]:
    """Like calculate_run, but returns (department_id, result): the ledger posts payroll cost per department."""
    run = get_run(db, run_id)
    rates, tax = load_rules(db, financial_year_of(run.period_start), run.period_end)
    return [(dept, calculate_employee_month(inp, rates, tax)) for _emp, inp, _role, dept in gather_inputs(db, run)]


def calculate_one(db: Session, employee_id: str, run_id: str) -> tuple[str, PayrollResult]:
    if db.get(Employee, employee_id) is None:
        raise not_found(f"Employee {employee_id}")
    rows = calculate_run(db, run_id, [employee_id])
    if not rows:
        raise not_found(f"Payroll for {employee_id} in {run_id}")
    return rows[0]
