
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base
from .errors import BusinessRuleError


class Department(Base):
    __tablename__ = "departments"
    department_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    department_name: Mapped[str] = mapped_column(String(100))
    cost_center: Mapped[str] = mapped_column(String(20))
    description: Mapped[str | None] = mapped_column(String(300), nullable=True)

class User(Base):
    __tablename__ = "users"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    email: Mapped[str] = mapped_column(String(150), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), index=True)
    employee_id: Mapped[str | None] = mapped_column(
        ForeignKey("employees.employee_id"),
        unique=True,
        nullable=True,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

class Role(Base):
    __tablename__ = "roles"
    role_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    department_id: Mapped[str] = mapped_column(ForeignKey("departments.department_id"), index=True)
    role_title: Mapped[str] = mapped_column(String(120))
    level: Mapped[int] = mapped_column(Integer)
    grade: Mapped[str] = mapped_column(String(60))
    band_min_annual: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    band_mid_annual: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    band_max_annual: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    overtime_eligible: Mapped[str] = mapped_column(String(1))  # Y / N
    band_year: Mapped[int] = mapped_column(Integer)


class Employee(Base):
    __tablename__ = "employees"
    employee_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    first_name: Mapped[str] = mapped_column(String(60))
    last_name: Mapped[str] = mapped_column(String(60))
    full_name: Mapped[str] = mapped_column(String(130), index=True)
    work_email: Mapped[str] = mapped_column(String(150), unique=True)
    gender: Mapped[str | None] = mapped_column(String(10), nullable=True)
    date_of_birth: Mapped[date | None] = mapped_column(Date, nullable=True)  # sensitive: never in lists
    hire_date: Mapped[date] = mapped_column(Date)
    exit_date: Mapped[date | None] = mapped_column(Date, nullable=True)  # NULL = still employed
    employment_status: Mapped[str] = mapped_column(String(20), index=True)
    employment_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    department_id: Mapped[str] = mapped_column(ForeignKey("departments.department_id"), index=True)
    role_id: Mapped[str] = mapped_column(ForeignKey("roles.role_id"), index=True)
    # Self-reference: a manager is just another employee. NULL only for the top person (CEO).
    manager_id: Mapped[str | None] = mapped_column(ForeignKey("employees.employee_id"), nullable=True, index=True)
    work_location: Mapped[str | None] = mapped_column(String(40), nullable=True)
    work_mode: Mapped[str | None] = mapped_column(String(20), nullable=True)
    highest_education: Mapped[str | None] = mapped_column(String(80), nullable=True)
    prior_experience_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    career_gap_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    commute_distance_km: Mapped[Decimal | None] = mapped_column(Numeric(5, 1), nullable=True)
    pf_applicable: Mapped[str] = mapped_column(String(1), default="Y")
    esi_applicable: Mapped[str] = mapped_column(String(1), default="N")
    notice_period_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    resignation_date: Mapped[date | None] = mapped_column(Date, nullable=True)  # NULL for people who did not resign
    exit_type: Mapped[str | None] = mapped_column(String(30), nullable=True)  # NULL while employed
    exit_reason: Mapped[str | None] = mapped_column(String(60), nullable=True)  # NULL while employed
    created_at: Mapped[date | None] = mapped_column(Date, nullable=True)


class EmployeeAssignment(Base):
    """History of department / role / manager. One row per period; effective_to NULL = current."""

    __tablename__ = "employee_assignments"
    assignment_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.employee_id"))
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    department_id: Mapped[str] = mapped_column(ForeignKey("departments.department_id"), index=True)
    role_id: Mapped[str] = mapped_column(ForeignKey("roles.role_id"))
    job_level: Mapped[int] = mapped_column(Integer)
    manager_id: Mapped[str | None] = mapped_column(ForeignKey("employees.employee_id"), nullable=True, index=True)
    change_reason: Mapped[str] = mapped_column(String(40))

    __table_args__ = (
        Index("ix_assignments_employee_from", "employee_id", "effective_from"),
        Index("ix_assignments_dept_dates", "department_id", "effective_from", "effective_to"),
    )


# ---------------------------------------------------------------------------
# Task 5 (LF-05): salary components, revisions and effective-dated structures
# ---------------------------------------------------------------------------
class SalaryComponent(Base):
    """Catalogue of pay items (BASIC, HRA, PF_EE ...). Reference data."""

    __tablename__ = "salary_components"
    component_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    component_name: Mapped[str] = mapped_column(String(80))
    component_type: Mapped[str] = mapped_column(String(30))  # EARNING / DEDUCTION / EMPLOYER_CONTRIBUTION
    taxable: Mapped[str] = mapped_column(String(1))
    calculation_rule: Mapped[str] = mapped_column(String(200))
    is_fixed: Mapped[str] = mapped_column(String(1))


class SalaryRevision(Base):
    """One row per change in fixed pay: joining pay, increment, promotion, correction."""

    __tablename__ = "salary_revisions"
    revision_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.employee_id"))
    effective_from: Mapped[date] = mapped_column(Date)
    revision_reason: Mapped[str] = mapped_column(String(40))
    previous_annual_fixed: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)  # NULL at joining
    new_annual_fixed: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    pct_change: Mapped[Decimal | None] = mapped_column(Numeric(6, 1), nullable=True)  # NULL at joining
    role_id_after: Mapped[str | None] = mapped_column(ForeignKey("roles.role_id"), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(12), nullable=True)  # a users.user_id (users table comes later); NULL at joining
    created_at: Mapped[date | None] = mapped_column(Date, nullable=True)

    __table_args__ = (Index("ix_revisions_employee_from", "employee_id", "effective_from"),)


class SalaryStructure(Base):
    """Effective-dated pay: one row per component per revision.

    The row is valid on a day D when  effective_from <= D  and  (effective_to IS NULL or D <= effective_to).
    effective_to is INCLUSIVE and equals (next effective_from - 1 day). NULL = still current.
    """

    __tablename__ = "salary_structures"
    structure_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.employee_id"))
    component_id: Mapped[str] = mapped_column(ForeignKey("salary_components.component_id"))
    component_name: Mapped[str] = mapped_column(String(80))
    component_type: Mapped[str] = mapped_column(String(30))
    monthly_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("salary_revisions.revision_id"), index=True)

    __table_args__ = (Index("ix_structures_employee_dates", "employee_id", "effective_from", "effective_to"),)


    # ---------------------------------------------------------------------------
# Task 6 (LF-06): attendance and leave
# ---------------------------------------------------------------------------
class LeaveType(Base):
    """Reference data: CL, SL, EL, ML, BL, LOP."""

    __tablename__ = "leave_types"
    leave_type_code: Mapped[str] = mapped_column(String(10), primary_key=True)
    leave_type_name: Mapped[str] = mapped_column(String(60))
    pay_type: Mapped[str] = mapped_column(String(10))  # Paid / Unpaid
    annual_quota_days: Mapped[int] = mapped_column(Integer)
    prorated_for_joiners: Mapped[str] = mapped_column(String(1))
    carry_forward_allowed: Mapped[str] = mapped_column(String(1))
    max_carry_forward_days: Mapped[int] = mapped_column(Integer)
    policy_note: Mapped[str | None] = mapped_column(String(200), nullable=True)


class Holiday(Base):
    """Company holidays. Together with weekends they decide which days count as working days."""

    __tablename__ = "holidays"
    holiday_date: Mapped[date] = mapped_column(Date, primary_key=True)
    holiday_name: Mapped[str] = mapped_column(String(100))
    holiday_type: Mapped[str] = mapped_column(String(20))
    weekday: Mapped[str] = mapped_column(String(10))
    falls_on_weekend: Mapped[str] = mapped_column(String(1))
    calendar_note: Mapped[str | None] = mapped_column(String(200), nullable=True)


class Attendance(Base):
    """One row per employee per working day (150,000+ rows)."""

    __tablename__ = "attendance"
    attendance_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.employee_id"))
    attendance_date: Mapped[date] = mapped_column(Date)
    weekday: Mapped[str] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(20))  # PRESENT, WFH, PAID_LEAVE, ABSENT_LOP, HALF_DAY_UNPAID, UNPAID_LEAVE
    leave_type_code: Mapped[str | None] = mapped_column(ForeignKey("leave_types.leave_type_code"), nullable=True)
    check_in: Mapped[str | None] = mapped_column(String(5), nullable=True)  # "HH:MM"; empty on leave and absent days
    check_out: Mapped[str | None] = mapped_column(String(5), nullable=True)  # also empty on MISSING_CHECKOUT rows
    hours_worked: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)  # NULL when MISSING_CHECKOUT
    overtime_hours: Mapped[Decimal] = mapped_column(Numeric(4, 1))
    late_flag: Mapped[str] = mapped_column(String(1))
    source: Mapped[str] = mapped_column(String(20))
    data_quality_flag: Mapped[str | None] = mapped_column(String(20), nullable=True)  # NULL = clean row
    department_id: Mapped[str] = mapped_column(ForeignKey("departments.department_id"))

    __table_args__ = (
        Index("ix_attendance_employee_date", "employee_id", "attendance_date", unique=True),
        Index("ix_attendance_date", "attendance_date"),
    )


class LeaveRequest(Base):
    """A request moves Pending -> Approved or Rejected (or Cancelled)."""

    __tablename__ = "leave_requests"
    leave_request_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.employee_id"))
    leave_type_code: Mapped[str] = mapped_column(ForeignKey("leave_types.leave_type_code"))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    days: Mapped[Decimal] = mapped_column(Numeric(5, 1))  # working days only; Numeric so a half day (0.5) fits later
    reason: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(12))  # Pending / Approved / Rejected / Cancelled
    applied_on: Mapped[date] = mapped_column(Date)
    approver_id: Mapped[str | None] = mapped_column(ForeignKey("employees.employee_id"), nullable=True)
    decided_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.user_id"),
        nullable=True,
)
    decided_on: Mapped[date | None] = mapped_column(Date, nullable=True)  # NULL while Pending

    __table_args__ = (Index("ix_leave_requests_employee_dates", "employee_id", "start_date", "end_date"),)


class LeaveBalance(Base):
    """Snapshot of each employee's CL / SL / EL balance (one row per employee, as of as_of_date)."""

    __tablename__ = "leave_balances"
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.employee_id"), primary_key=True)
    as_of_date: Mapped[date] = mapped_column(Date)
    financial_year: Mapped[str] = mapped_column(String(10))
    cl_entitlement: Mapped[Decimal] = mapped_column(Numeric(6, 1))
    cl_used: Mapped[Decimal] = mapped_column(Numeric(6, 1))
    cl_balance: Mapped[Decimal] = mapped_column(Numeric(6, 1))
    sl_entitlement: Mapped[Decimal] = mapped_column(Numeric(6, 1))
    sl_used: Mapped[Decimal] = mapped_column(Numeric(6, 1))
    sl_balance: Mapped[Decimal] = mapped_column(Numeric(6, 1))
    el_used_fy: Mapped[Decimal] = mapped_column(Numeric(6, 1))
    el_balance: Mapped[Decimal] = mapped_column(Numeric(6, 1))
    pending_days: Mapped[Decimal] = mapped_column(Numeric(6, 1))


# ---------------------------------------------------------------------------
# Task 7 (LF-07): payroll rules, runs, the official answer key and the monthly inputs
# ---------------------------------------------------------------------------
class StatutoryRate(Base):
    """PF, ESI, professional tax and overtime parameters (reference data)."""

    __tablename__ = "statutory_rates"
    parameter: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    unit: Mapped[str] = mapped_column(String(40))
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    effective_from: Mapped[date] = mapped_column(Date)


class TaxSlab(Base):
    """Sample income-tax slabs by financial year (reference data)."""

    __tablename__ = "tax_slabs"
    slab_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    regime: Mapped[str] = mapped_column(String(10))
    financial_year: Mapped[str] = mapped_column(String(10), index=True)
    income_from: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    income_to: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)  # NULL = no upper limit
    rate_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    effective_from: Mapped[date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)


class TaxParameter(Base):
    """Standard deduction, rebate threshold and cess used by the TDS rule.

    Task 14: DATED. A parameter can have several versions; the one in force on a date is the row with the
    latest effective_from that is on or before that date. Old versions are never overwritten by a new tax year."""

    __tablename__ = "tax_parameters"
    parameter: Mapped[str] = mapped_column(String(40), primary_key=True)
    effective_from: Mapped[date] = mapped_column(Date, primary_key=True, default=date(2025, 4, 1), server_default="2025-04-01")
    value: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)


class TaxRuleAudit(Base):
    """Task 14: who changed which tax rule, when, from what to what, and why. Rows are only ever added."""

    __tablename__ = "tax_rule_audit"
    audit_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    changed_at: Mapped[str] = mapped_column(String(19))  # "2026-11-06 10:15:00" (UTC)
    changed_by: Mapped[str] = mapped_column(String(40))
    rule_type: Mapped[str] = mapped_column(String(12))  # SLAB or PARAMETER
    rule_key: Mapped[str] = mapped_column(String(60))  # e.g. "NEW/FY2026-27/TS-010" or "standard_deduction"
    effective_from: Mapped[date] = mapped_column(Date)
    old_value: Mapped[str | None] = mapped_column(String(300), nullable=True)
    new_value: Mapped[str] = mapped_column(String(300))
    reason: Mapped[str] = mapped_column(String(300))


class PayrollRun(Base):
    """One monthly payroll run (the official header row)."""

    __tablename__ = "payroll_runs"
    run_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    pay_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    employees_paid: Mapped[int] = mapped_column(Integer)
    total_gross: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    total_deductions: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    total_net: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    total_employer_contributions: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    total_employer_cost: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    status: Mapped[str] = mapped_column(String(30))
    run_by: Mapped[str | None] = mapped_column(String(12), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(12), nullable=True)
    created_at: Mapped[str | None] = mapped_column(String(19), nullable=True)  # "2025-04-29 10:00:00"
    approved_at: Mapped[str | None] = mapped_column(String(19), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(40), nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(12), nullable=True)  # links to the ledger in Task 9
    calculation_version: Mapped[str | None] = mapped_column(String(30), nullable=True)


class PayrollItem(Base):
    """The OFFICIAL answer key: one row per employee per month. The engine never reads this table to
    calculate pay; it is only used to compare the engine's output (Task 7) and to test it."""

    __tablename__ = "payroll_items"
    payroll_item_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("payroll_runs.run_id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.employee_id"), index=True)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    department_id: Mapped[str] = mapped_column(ForeignKey("departments.department_id"))
    role_id: Mapped[str] = mapped_column(ForeignKey("roles.role_id"))
    calendar_days: Mapped[int] = mapped_column(Integer)
    days_employed: Mapped[int] = mapped_column(Integer)
    lop_days: Mapped[Decimal] = mapped_column(Numeric(5, 1))
    payable_days: Mapped[Decimal] = mapped_column(Numeric(5, 1))
    monthly_fixed_gross: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    basic: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    hra: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    conveyance: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    medical: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    special_allowance: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    earned_fixed_pay: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    overtime_hours_paid: Mapped[Decimal] = mapped_column(Numeric(6, 1))
    overtime_pay: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    variable_pay: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    variable_pay_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    gross_pay: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    pf_employee: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    esi_employee: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    professional_tax: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    tds: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    other_deductions: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    total_deductions: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    net_pay: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    pf_employer: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    esi_employer: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    employer_cost: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    calculation_note: Mapped[str | None] = mapped_column(String(200), nullable=True)

    __table_args__ = (Index("ix_payroll_items_run_employee", "run_id", "employee_id", unique=True),)


class PayrollAdjustment(Base):
    """INPUTS the engine cannot calculate: bonuses, incentives, spot awards and other deductions (loans, advances).
    HR approves them each month; the engine takes them as given. Loaded from the variable-pay columns of payroll_items.csv."""

    __tablename__ = "payroll_adjustments"
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.employee_id"), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("payroll_runs.run_id"), primary_key=True)
    variable_pay: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    variable_pay_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    other_deductions: Mapped[Decimal] = mapped_column(Numeric(14, 2))


# ---------------------------------------------------------------------------
# Task 9 (LF-09): chart of accounts and the double-entry journal
# ---------------------------------------------------------------------------
class Account(Base):
    """One line of the chart of accounts. Group accounts (1000, 2000 ...) only add up their children."""

    __tablename__ = "chart_of_accounts"
    account_code: Mapped[str] = mapped_column(String(10), primary_key=True)
    account_name: Mapped[str] = mapped_column(String(80))
    account_type: Mapped[str] = mapped_column(String(12))  # ASSET, LIABILITY, EQUITY, INCOME, EXPENSE
    normal_balance: Mapped[str] = mapped_column(String(6))  # DEBIT or CREDIT: the side that makes the balance grow
    parent_code: Mapped[str | None] = mapped_column(ForeignKey("chart_of_accounts.account_code"), nullable=True, index=True)
    is_group: Mapped[str] = mapped_column(String(1))  # Y = cannot be posted to
    statement: Mapped[str] = mapped_column(String(20))  # Balance Sheet or Profit & Loss
    is_active: Mapped[str] = mapped_column(String(1))


class JournalEntry(Base):
    """A posted entry. IMMUTABLE: it is never edited or deleted, only reversed by a new entry."""

    __tablename__ = "journal_entries"
    entry_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    entry_date: Mapped[date] = mapped_column(Date, index=True)
    posting_period: Mapped[str] = mapped_column(String(7))  # "2025-04"
    financial_year: Mapped[str] = mapped_column(String(7))  # "2025-26"
    description: Mapped[str] = mapped_column(String(200))
    source_type: Mapped[str] = mapped_column(String(30))
    source_id: Mapped[str] = mapped_column(String(30))
    idempotency_key: Mapped[str | None] = mapped_column(
        String(40), nullable=True
    )
    status: Mapped[str] = mapped_column(String(10))  # POSTED
    total_debit: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    total_credit: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    reversal_of_source_id: Mapped[str | None] = mapped_column(String(30), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(12), nullable=True)
    created_at: Mapped[str | None] = mapped_column(String(19), nullable=True)
    # our own link for reversals made by this system (NULL for the entries that came with the dataset)
    reverses_entry_id: Mapped[str | None] = mapped_column(ForeignKey("journal_entries.entry_id"), nullable=True)

    __table_args__ = (
        Index("ix_journal_entries_source", "source_type", "source_id"),
        Index("ix_journal_entries_status_date", "status", "entry_date"),
        Index(
            "uq_journal_entries_idempotency_key",
            "idempotency_key",
            unique=True,
        ),
    )

class JournalLine(Base):
    """One debit or credit line of an entry. IMMUTABLE like its entry."""

    __tablename__ = "journal_lines"
    line_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    entry_id: Mapped[str] = mapped_column(ForeignKey("journal_entries.entry_id"), index=True)
    line_no: Mapped[int] = mapped_column(Integer)
    account_code: Mapped[str] = mapped_column(ForeignKey("chart_of_accounts.account_code"), index=True)
    debit: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    credit: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    cost_center_department_id: Mapped[str | None] = mapped_column(ForeignKey("departments.department_id"), nullable=True)
    line_description: Mapped[str | None] = mapped_column(String(200), nullable=True)

    __table_args__ = (
        Index("ix_journal_lines_entry_account_amounts", "entry_id", "account_code", "debit", "credit"),
        Index("ix_journal_lines_account_entry", "account_code", "entry_id"),
    )


# ---------------------------------------------------------------------------
# Task 10 (LF-10): clients, invoices, invoice lines and payments
# ---------------------------------------------------------------------------
class Client(Base):
    __tablename__ = "clients"
    client_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    client_name: Mapped[str] = mapped_column(String(120))
    industry: Mapped[str | None] = mapped_column(String(60), nullable=True)
    city: Mapped[str | None] = mapped_column(String(60), nullable=True)
    state_or_region: Mapped[str | None] = mapped_column(String(60), nullable=True)
    country: Mapped[str] = mapped_column(String(3))
    client_type: Mapped[str] = mapped_column(String(12))  # DOMESTIC (18% GST) or EXPORT (no GST)
    gst_registration: Mapped[str | None] = mapped_column(String(30), nullable=True)
    payment_terms_days: Mapped[int] = mapped_column(Integer)
    payment_behaviour: Mapped[str | None] = mapped_column(String(20), nullable=True)
    primary_service_line: Mapped[str | None] = mapped_column(ForeignKey("chart_of_accounts.account_code"), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(120), nullable=True)
    onboarded_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_active: Mapped[str] = mapped_column(String(1))


class Invoice(Base):
    """Status flow: DRAFT -> SENT -> PARTIALLY_PAID -> PAID, with OVERDUE for late ones and CANCELLED. Only SENT and later are in the ledger."""

    __tablename__ = "invoices"
    invoice_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    invoice_number: Mapped[str] = mapped_column(String(20), unique=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.client_id"), index=True)
    invoice_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date] = mapped_column(Date)
    service_line_account: Mapped[str] = mapped_column(ForeignKey("chart_of_accounts.account_code"))
    currency: Mapped[str] = mapped_column(String(3))
    subtotal: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    gst_rate_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    gst_amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    amount_paid: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    balance_due: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    status: Mapped[str] = mapped_column(String(16), index=True)
    last_payment_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    po_number: Mapped[str | None] = mapped_column(String(30), nullable=True)
    carried_in_from_prior_period: Mapped[str] = mapped_column(String(1))  # Y = already inside the opening balance of 1 April 2025
    created_by: Mapped[str | None] = mapped_column(String(12), nullable=True)
    created_at: Mapped[str | None] = mapped_column(String(19), nullable=True)
    ledger_entry_id: Mapped[str | None] = mapped_column(ForeignKey("journal_entries.entry_id"), nullable=True)


class InvoiceItem(Base):
    __tablename__ = "invoice_items"
    invoice_item_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.invoice_id"), index=True)
    line_no: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    revenue_account: Mapped[str] = mapped_column(ForeignKey("chart_of_accounts.account_code"))


class InvoicePayment(Base):
    __tablename__ = "invoice_payments"
    payment_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.invoice_id"), index=True)
    payment_date: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    payment_mode: Mapped[str] = mapped_column(String(20))
    reference_no: Mapped[str | None] = mapped_column(String(30), nullable=True)
    received_by: Mapped[str | None] = mapped_column(String(12), nullable=True)
    ledger_entry_id: Mapped[str | None] = mapped_column(ForeignKey("journal_entries.entry_id"), nullable=True)



# ---------------------------------------------------------------------------
# Task 11 (LF-11): vendors and expense bills
# ---------------------------------------------------------------------------
class Vendor(Base):
    __tablename__ = "vendors"

    vendor_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    vendor_name: Mapped[str] = mapped_column(String(120))
    primary_expense_account: Mapped[str] = mapped_column(
        ForeignKey("chart_of_accounts.account_code")
    )
    payment_terms_days: Mapped[int] = mapped_column(Integer)
    city: Mapped[str | None] = mapped_column(String(60), nullable=True)
    gst_registration: Mapped[str | None] = mapped_column(
        String(30), nullable=True
    )
    is_active: Mapped[str] = mapped_column(String(1))


class Expense(Base):
    __tablename__ = "expenses"

    expense_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    expense_date: Mapped[date] = mapped_column(Date, index=True)
    category_account: Mapped[str] = mapped_column(
        ForeignKey("chart_of_accounts.account_code")
    )
    vendor_id: Mapped[str] = mapped_column(
        ForeignKey("vendors.vendor_id"), index=True
    )
    bill_reference: Mapped[str] = mapped_column(String(30))
    description: Mapped[str] = mapped_column(String(200))
    department_id: Mapped[str | None] = mapped_column(
        ForeignKey("departments.department_id"), nullable=True
    )
    amount_excl_gst: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    gst_rate_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    gst_amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    due_date: Mapped[date] = mapped_column(Date)
    paid_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    payment_mode: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )
    submitted_by: Mapped[str | None] = mapped_column(
        String(12), nullable=True
    )
    approved_by: Mapped[str | None] = mapped_column(
        String(12), nullable=True
    )
    ledger_entry_id: Mapped[str | None] = mapped_column(
        ForeignKey("journal_entries.entry_id"), nullable=True
    )
    payment_ledger_entry_id: Mapped[str | None] = mapped_column(
        ForeignKey("journal_entries.entry_id"), nullable=True
    )

    __table_args__ = (Index("ix_expenses_vendor_date", "vendor_id", "expense_date"),)
# ---------------------------------------------------------------------------
# Posted entries are READ-ONLY.
#  Any attempt to change or delete one through the ORM is refused.
# (The data loader clears and reloads the whole ledger with bulk statements for rebuilds; in production the same rule would also
#  be enforced by database permissions or triggers.)
# ---------------------------------------------------------------------------
def _block_ledger_change(_mapper, _connection, target):
    raise BusinessRuleError(
        f"{type(target).__name__} is posted and read-only. Post a reversing entry instead (POST /ledger/entries/{{entry_id}}/reverse).", 409
    )


for _model in (JournalEntry, JournalLine):
    event.listen(_model, "before_update", _block_ledger_change)
    event.listen(_model, "before_delete", _block_ledger_change)


# ---------------------------------------------------------------------------
# Task 16: background jobs (progress lives in the database, so any API process can answer "how far is it?")
# ---------------------------------------------------------------------------
class BackgroundJob(Base):
    __tablename__ = "background_jobs"
    job_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)
    status: Mapped[str] = mapped_column(String(12), index=True)  # QUEUED, RUNNING, SUCCEEDED, FAILED
    total: Mapped[int] = mapped_column(Integer, default=0)
    done: Mapped[int] = mapped_column(Integer, default=0)
    params: Mapped[str | None] = mapped_column(String(2000), nullable=True)  # JSON text
    result: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON text
    error: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    requested_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
