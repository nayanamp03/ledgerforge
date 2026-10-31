"""One SQLAlchemy model per table.

Task 2 (LF-02): Department, Role, Employee, EmployeeAssignment
Task 5 (LF-05): SalaryComponent, SalaryRevision, SalaryStructure  (added below)

Money is ALWAYS Numeric/Decimal, never float.
"""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, event
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base
from .errors import BusinessRuleError


class Department(Base):
    __tablename__ = "departments"
    department_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    department_name: Mapped[str] = mapped_column(String(100))
    cost_center: Mapped[str] = mapped_column(String(20))
    description: Mapped[str | None] = mapped_column(String(300), nullable=True)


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
# Task 7 (LF-07): Payroll engine and statutory tax data
# ---------------------------------------------------------------------------

class PayrollRun(Base):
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
    created_at: Mapped[str | None] = mapped_column(String(19), nullable=True)
    approved_at: Mapped[str | None] = mapped_column(String(19), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(40), nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(12), nullable=True)
    calculation_version: Mapped[str | None] = mapped_column(String(30), nullable=True)


class StatutoryRate(Base):
    __tablename__ = "statutory_rates"

    parameter: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    unit: Mapped[str] = mapped_column(String(40))
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    effective_from: Mapped[date] = mapped_column(Date)


class TaxParameter(Base):
    __tablename__ = "tax_parameters"

    parameter: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)


class TaxSlab(Base):
    __tablename__ = "tax_slabs"

    slab_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    regime: Mapped[str] = mapped_column(String(10))
    financial_year: Mapped[str] = mapped_column(String(10))
    income_from: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    income_to: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    rate_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    effective_from: Mapped[date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)

    __table_args__ = (
        Index("ix_tax_slabs_financial_year", "financial_year"),
    )


class PayrollAdjustment(Base):
    __tablename__ = "payroll_adjustments"

    employee_id: Mapped[str] = mapped_column(
        ForeignKey("employees.employee_id"), primary_key=True
    )
    run_id: Mapped[str] = mapped_column(
        ForeignKey("payroll_runs.run_id"), primary_key=True
    )
    variable_pay: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    variable_pay_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    other_deductions: Mapped[Decimal] = mapped_column(Numeric(14, 2))


class PayrollItem(Base):
    __tablename__ = "payroll_items"

    payroll_item_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("payroll_runs.run_id"))
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.employee_id"))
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

    __table_args__ = (
        Index("ix_payroll_items_employee_id", "employee_id"),
        Index("ix_payroll_items_run_employee", "run_id", "employee_id", unique=True),
        Index("ix_payroll_items_run_id", "run_id"),
    )


# ---------------------------------------------------------------------------
# Task 9 and 10 reference tables (LF-09, LF-10): the chart of accounts and the clients
# ---------------------------------------------------------------------------
class ChartAccount(Base):
    """The map of money. Group accounts (is_group = 'Y') only add up their children; entries post to the others."""

    __tablename__ = "chart_of_accounts"
    account_code: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_name: Mapped[str] = mapped_column(String(60))
    account_type: Mapped[str] = mapped_column(String(10))  # ASSET, LIABILITY, EQUITY, INCOME, EXPENSE
    normal_balance: Mapped[str] = mapped_column(String(6))  # DEBIT or CREDIT: the side that increases the account
    parent_code: Mapped[int | None] = mapped_column(ForeignKey("chart_of_accounts.account_code"), nullable=True)
    is_group: Mapped[str] = mapped_column(String(1))
    statement: Mapped[str] = mapped_column(String(20))  # Balance Sheet or Profit & Loss
    is_active: Mapped[str] = mapped_column(String(1))


class Client(Base):
    """Who we invoice. primary_service_line is the income account their work is booked to."""

    __tablename__ = "clients"
    client_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    client_name: Mapped[str] = mapped_column(String(80))
    industry: Mapped[str] = mapped_column(String(40))
    city: Mapped[str] = mapped_column(String(40))
    state_or_region: Mapped[str] = mapped_column(String(40))
    country: Mapped[str] = mapped_column(String(2))
    client_type: Mapped[str] = mapped_column(String(10))  # DOMESTIC or EXPORT
    gst_registration: Mapped[str | None] = mapped_column(String(30), nullable=True)  # empty for export clients
    payment_terms_days: Mapped[int] = mapped_column(Integer)
    payment_behaviour: Mapped[str] = mapped_column(String(10))  # prompt, normal, slow, risky
    primary_service_line: Mapped[int] = mapped_column(ForeignKey("chart_of_accounts.account_code"))
    contact_email: Mapped[str] = mapped_column(String(80))
    onboarded_on: Mapped[date] = mapped_column(Date)
    is_active: Mapped[str] = mapped_column(String(1))



# ---------------------------------------------------------------------------
# Task 9 (LF-09): the double-entry ledger. Columns follow data_dictionary.csv exactly.
# ---------------------------------------------------------------------------
class JournalEntry(Base):
    """One posted business event. Immutable: corrections are made by a reversing entry (see services/ledger.py)."""

    __tablename__ = "journal_entries"
    entry_id: Mapped[str] = mapped_column(String(10), primary_key=True)  # JE-000001
    entry_date: Mapped[date] = mapped_column(Date)
    posting_period: Mapped[str] = mapped_column(String(7))  # accounting month, YYYY-MM
    financial_year: Mapped[str] = mapped_column(String(7))  # 2025-26 (April to March)
    description: Mapped[str] = mapped_column(String(255))
    source_type: Mapped[str] = mapped_column(String(24))  # PAYROLL_RUN, INVOICE, INVOICE_PAYMENT, MANUAL, ...
    source_id: Mapped[str] = mapped_column(String(30))  # id of the document that caused the entry
    status: Mapped[str] = mapped_column(String(10))  # POSTED
    total_debit: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    total_credit: Mapped[Decimal] = mapped_column(Numeric(16, 2))  # always equals total_debit
    reversal_of_source_id: Mapped[str | None] = mapped_column(String(30), nullable=True)
    created_by: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(DateTime)

    __table_args__ = (
        Index("ix_journal_entries_date", "entry_date"),
        Index("ix_journal_entries_period", "posting_period"),
        Index("ix_journal_entries_source", "source_type", "source_id"),
    )


class JournalLine(Base):
    """One debit or one credit inside an entry. A line is never both."""

    __tablename__ = "journal_lines"
    line_id: Mapped[str] = mapped_column(String(10), primary_key=True)  # JL-000001
    entry_id: Mapped[str] = mapped_column(ForeignKey("journal_entries.entry_id"))
    line_no: Mapped[int] = mapped_column(Integer)
    account_code: Mapped[int] = mapped_column(ForeignKey("chart_of_accounts.account_code"))
    debit: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    credit: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    cost_center_department_id: Mapped[str | None] = mapped_column(ForeignKey("departments.department_id"), nullable=True)
    line_description: Mapped[str | None] = mapped_column(String(255), nullable=True)

    __table_args__ = (
        Index("ix_journal_lines_entry_line", "entry_id", "line_no", unique=True),
        Index("ix_journal_lines_account", "account_code"),
        CheckConstraint("debit >= 0 AND credit >= 0 AND (debit = 0 OR credit = 0)", name="ck_journal_line_one_side"),
    )


# Posted entries are read-only. Changing or deleting one through the ORM is refused here, in the model,
# so no endpoint or script can do it by accident. (The loader clears tables with bulk deletes to reload test data;
# a production database would also take away UPDATE and DELETE permission on these two tables.)
@event.listens_for(JournalEntry, "before_update")
@event.listens_for(JournalEntry, "before_delete")
@event.listens_for(JournalLine, "before_update")
@event.listens_for(JournalLine, "before_delete")
def _posted_entries_are_read_only(mapper, connection, target):
    raise BusinessRuleError(
        "Posted journal entries cannot be edited or deleted. Post a reversing entry instead.", 409
    )


# ---------------------------------------------------------------------------
# Task 10 (LF-10): invoices and payments. Columns follow data_dictionary.csv exactly.
# ---------------------------------------------------------------------------
class Invoice(Base):
    """A bill to a client. DRAFT and CANCELLED invoices never touch the ledger; the others have a ledger entry."""

    __tablename__ = "invoices"
    invoice_id: Mapped[str] = mapped_column(String(10), primary_key=True)  # INV-00001
    invoice_number: Mapped[str] = mapped_column(String(20))  # INV/2025-26/0001, the number the client sees
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.client_id"))
    invoice_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date] = mapped_column(Date)
    service_line_account: Mapped[int] = mapped_column(ForeignKey("chart_of_accounts.account_code"))
    currency: Mapped[str] = mapped_column(String(3))
    subtotal: Mapped[Decimal] = mapped_column(Numeric(16, 2))  # before GST
    gst_rate_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2))  # 18 domestic, 0 export
    gst_amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    amount_paid: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    balance_due: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    status: Mapped[str] = mapped_column(String(16))  # DRAFT, SENT, PARTIALLY_PAID, PAID, OVERDUE, CANCELLED
    last_payment_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    po_number: Mapped[str | None] = mapped_column(String(20), nullable=True)
    carried_in_from_prior_period: Mapped[str] = mapped_column(String(1))  # Y if invoiced before 1 April 2025 and still open then
    created_by: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(DateTime)
    ledger_entry_id: Mapped[str | None] = mapped_column(String(10), nullable=True)  # JE-... once posted

    __table_args__ = (Index("ix_invoices_client", "client_id"), Index("ix_invoices_status", "status"), Index("ix_invoices_number", "invoice_number"))


class InvoiceItem(Base):
    __tablename__ = "invoice_items"
    invoice_item_id: Mapped[str] = mapped_column(String(10), primary_key=True)  # II-000001
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.invoice_id"))
    line_no: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(String(100))
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    revenue_account: Mapped[int] = mapped_column(ForeignKey("chart_of_accounts.account_code"))

    __table_args__ = (Index("ix_invoice_items_invoice", "invoice_id"),)


class InvoicePayment(Base):
    """Money received against an invoice."""

    __tablename__ = "invoice_payments"
    payment_id: Mapped[str] = mapped_column(String(10), primary_key=True)  # PAY-00001
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.invoice_id"))
    payment_date: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    payment_mode: Mapped[str] = mapped_column(String(20))  # NEFT, RTGS, Wire Transfer, UPI Business
    reference_no: Mapped[str] = mapped_column(String(30))
    received_by: Mapped[str] = mapped_column(String(10))
    ledger_entry_id: Mapped[str | None] = mapped_column(String(10), nullable=True)

    __table_args__ = (Index("ix_invoice_payments_invoice", "invoice_id"),)
