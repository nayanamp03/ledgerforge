from pydantic import BaseModel, ConfigDict
class DepartmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    department_id: str
    department_name: str
    cost_center: str
    description: str | None = None


# ======================================================================== Task 4: employees
import re
from datetime import date
from decimal import Decimal
from typing import Generic, Literal, TypeVar

from pydantic import Field, field_validator, model_validator

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"  # simple on purpose: the dataset uses @znova-demo.example
T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int
    pages: int


class EmployeeListItem(BaseModel):
    """What a LIST shows: enough to find a person. No date of birth, no personal details."""

    model_config = ConfigDict(from_attributes=True)
    employee_id: str
    full_name: str
    work_email: str
    department_id: str
    role_id: str
    manager_id: str | None = None
    employment_status: str
    work_location: str | None = None
    hire_date: date
    exit_date: date | None = None


class EmployeeDetail(EmployeeListItem):
    """What ONE employee shows. Still no date_of_birth (it will need role-based access in Task 13)."""

    first_name: str
    last_name: str
    gender: str | None = None
    employment_type: str | None = None
    work_mode: str | None = None
    highest_education: str | None = None
    pf_applicable: str
    esi_applicable: str
    notice_period_days: int | None = None
    resignation_date: date | None = None
    exit_type: str | None = None
    exit_reason: str | None = None


class EmployeeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    first_name: str = Field(min_length=1, max_length=60)
    last_name: str = Field(min_length=1, max_length=60)
    work_email: str = Field(max_length=150, pattern=EMAIL_PATTERN)
    gender: Literal["Male", "Female", "Other"] | None = None
    date_of_birth: date | None = None
    hire_date: date
    department_id: str = Field(min_length=1, max_length=10)
    role_id: str = Field(min_length=1, max_length=10)
    manager_id: str | None = Field(default=None, max_length=12)
    employment_type: Literal["Permanent", "Fixed-Term Contract"] = "Permanent"
    work_location: str | None = Field(default=None, max_length=40)
    work_mode: Literal["Hybrid", "Remote", "Onsite"] | None = None
    pf_applicable: Literal["Y", "N"] = "Y"
    esi_applicable: Literal["Y", "N"] = "N"

    @model_validator(mode="after")
    def _age_and_dates(self):
        if self.date_of_birth:
            age_years = (self.hire_date - self.date_of_birth).days / 365.25
            if age_years < 18:
                raise ValueError("employee must be at least 18 years old on the hire date")
        return self


class EmployeeUpdate(BaseModel):
    """PATCH: send only what changes. employee_id, hire_date and exit_date cannot be patched (use DELETE to exit)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    first_name: str | None = Field(default=None, min_length=1, max_length=60)
    last_name: str | None = Field(default=None, min_length=1, max_length=60)
    work_email: str | None = Field(default=None, max_length=150, pattern=EMAIL_PATTERN)
    gender: Literal["Male", "Female", "Other"] | None = None
    date_of_birth: date | None = None
    department_id: str | None = Field(default=None, max_length=10)
    role_id: str | None = Field(default=None, max_length=10)
    manager_id: str | None = Field(default=None, max_length=12)
    employment_type: Literal["Permanent", "Fixed-Term Contract"] | None = None
    work_location: str | None = Field(default=None, max_length=40)
    work_mode: Literal["Hybrid", "Remote", "Onsite"] | None = None
    pf_applicable: Literal["Y", "N"] | None = None
    esi_applicable: Literal["Y", "N"] | None = None

    @model_validator(mode="after")
    def _not_empty(self):
        if not self.model_fields_set:
            raise ValueError("send at least one field to change")
        return self


class TeamOut(BaseModel):
    manager_id: str
    include_exited: bool
    team_size: int
    members: list[EmployeeListItem]


class MemberOut(BaseModel):
    """One person in a department on a given date (from assignment history)."""

    model_config = ConfigDict(from_attributes=True)
    employee_id: str
    full_name: str
    role_id: str
    assigned_from: date
    assigned_to: date | None = None


# ======================================================================== Task 5: salary
class ComponentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    component_id: str
    component_name: str
    component_type: str
    monthly_amount: Decimal


class StructureOut(BaseModel):
    employee_id: str
    on: date
    revision_id: str
    effective_from: date
    effective_to: date | None
    monthly_gross: Decimal
    components: list[ComponentOut]


class RevisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    revision_id: str
    employee_id: str
    effective_from: date
    revision_reason: str
    previous_annual_fixed: Decimal | None
    new_annual_fixed: Decimal
    pct_change: Decimal | None
    role_id_after: str | None
    approved_by: str | None
    large_raise: bool = False  # True when the raise is above 20%


class RevisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    effective_from: date
    new_annual_fixed: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    reason: Literal["Joining", "Annual Increment", "Promotion", "Market Correction"]
    approved_by: str | None = Field(default=None, max_length=12)
    role_id_after: str | None = Field(default=None, max_length=10)


class RevisionCreated(BaseModel):
    revision: RevisionOut
    structure: StructureOut

# ======================================================================== Task 6: attendance and leave
class AttendanceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    attendance_id: str
    employee_id: str
    attendance_date: date
    weekday: str
    status: str
    leave_type_code: str | None
    check_in: str | None
    check_out: str | None
    hours_worked: Decimal | None  # empty when the check-out is missing
    overtime_hours: Decimal
    late_flag: str
    source: str
    data_quality_flag: str | None


class MonthlySummaryOut(BaseModel):
    employee_id: str
    month: str
    working_days: int  # weekdays minus company holidays
    days_recorded: int  # attendance rows that exist for the month
    present_days: Decimal  # office + work from home + half days counted as 0.5
    wfh_days: Decimal  # the work-from-home part of present_days
    paid_leave_days: Decimal
    lop_days: Decimal  # loss-of-pay days (Task 7 turns these into a deduction)
    half_days: int
    late_days: int
    overtime_hours: Decimal
    missing_checkout_days: int  # days counted as present although the check-out is missing


class LeaveApplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    employee_id: str = Field(max_length=12)
    leave_type_code: str = Field(max_length=10, description="CL, SL, EL, ML, BL or LOP")
    start_date: date
    end_date: date
    reason: str | None = Field(default=None, max_length=100)


class LeaveDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    approver_id: str = Field(max_length=12, description="The employee who decides (not the requester)")


class LeaveRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    leave_request_id: str
    employee_id: str
    leave_type_code: str
    start_date: date
    end_date: date
    days: Decimal  # working days only
    reason: str | None
    status: str
    applied_on: date
    approver_id: str | None
    decided_on: date | None


class LeaveBalanceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    employee_id: str
    as_of_date: date
    financial_year: str
    cl_entitlement: Decimal
    cl_used: Decimal
    cl_balance: Decimal
    sl_entitlement: Decimal
    sl_used: Decimal
    sl_balance: Decimal
    el_used_fy: Decimal
    el_balance: Decimal
    pending_days: Decimal    
    esi_applicable: Literal["Y", "N"] | None = None

    @model_validator(mode="after")
    def _not_empty(self):
        if not self.model_fields_set:
            raise ValueError("send at least one field to change")
        return self


class TeamOut(BaseModel):
    manager_id: str
    include_exited: bool
    team_size: int
    members: list[EmployeeListItem]


class MemberOut(BaseModel):
    """One person in a department on a given date (from assignment history)."""

    model_config = ConfigDict(from_attributes=True)
    employee_id: str
    full_name: str
    role_id: str
    assigned_from: date
    assigned_to: date | None = None


# ======================================================================== Task 5: salary
class ComponentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    component_id: str
    component_name: str
    component_type: str
    monthly_amount: Decimal


class StructureOut(BaseModel):
    employee_id: str
    on: date
    revision_id: str
    effective_from: date
    effective_to: date | None
    monthly_gross: Decimal
    components: list[ComponentOut]


class RevisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    revision_id: str
    employee_id: str
    effective_from: date
    revision_reason: str
    previous_annual_fixed: Decimal | None
    new_annual_fixed: Decimal
    pct_change: Decimal | None
    role_id_after: str | None
    approved_by: str | None
    large_raise: bool = False  # True when the raise is above 20%


class RevisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    effective_from: date
    new_annual_fixed: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    reason: Literal["Joining", "Annual Increment", "Promotion", "Market Correction"]
    approved_by: str | None = Field(default=None, max_length=12)
    role_id_after: str | None = Field(default=None, max_length=10)


class RevisionCreated(BaseModel):
    revision: RevisionOut
    structure: StructureOut

# ======================================================================== Task 6: attendance and leave
class AttendanceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    attendance_id: str
    employee_id: str
    attendance_date: date
    weekday: str
    status: str
    leave_type_code: str | None
    check_in: str | None
    check_out: str | None
    hours_worked: Decimal | None  # empty when the check-out is missing
    overtime_hours: Decimal
    late_flag: str
    source: str
    data_quality_flag: str | None


class MonthlySummaryOut(BaseModel):
    employee_id: str
    month: str
    working_days: int  # weekdays minus company holidays
    days_recorded: int  # attendance rows that exist for the month
    present_days: Decimal  # office + work from home + half days counted as 0.5
    wfh_days: Decimal  # the work-from-home part of present_days
    paid_leave_days: Decimal
    lop_days: Decimal  # loss-of-pay days (Task 7 turns these into a deduction)
    half_days: int
    late_days: int
    overtime_hours: Decimal
    missing_checkout_days: int  # days counted as present although the check-out is missing


class LeaveApplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    employee_id: str = Field(max_length=12)
    leave_type_code: str = Field(max_length=10, description="CL, SL, EL, ML, BL or LOP")
    start_date: date
    end_date: date
    reason: str | None = Field(default=None, max_length=100)


class LeaveDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    approver_id: str = Field(max_length=12, description="The employee who decides (not the requester)")


class LeaveRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    leave_request_id: str
    employee_id: str
    leave_type_code: str
    start_date: date
    end_date: date
    days: Decimal  # working days only
    reason: str | None
    status: str
    applied_on: date
    approver_id: str | None
    decided_on: date | None


class LeaveBalanceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    employee_id: str
    as_of_date: date
    financial_year: str
    cl_entitlement: Decimal
    cl_used: Decimal
    cl_balance: Decimal
    sl_entitlement: Decimal
    sl_used: Decimal
    sl_balance: Decimal
    el_used_fy: Decimal
    el_balance: Decimal
    pending_days: Decimal


# ======================================================================== Task 7: payroll engine
class PayrollResultOut(BaseModel):
    """Every number a payslip needs, as calculated by the engine for one employee and one month."""

    run_id: str
    employee_id: str
    period_start: date
    period_end: date
    calendar_days: int
    days_employed: int
    lop_days: Decimal
    payable_days: Decimal
    monthly_fixed_gross: Decimal
    basic: Decimal
    hra: Decimal
    conveyance: Decimal
    medical: Decimal
    special_allowance: Decimal
    earned_fixed_pay: Decimal
    overtime_hours_paid: Decimal
    overtime_pay: Decimal
    variable_pay: Decimal
    gross_pay: Decimal
    pf_employee: Decimal
    esi_employee: Decimal
    professional_tax: Decimal
    tds: Decimal
    other_deductions: Decimal
    total_deductions: Decimal
    net_pay: Decimal
    pf_employer: Decimal
    esi_employer: Decimal
    employer_cost: Decimal
    explanation: list[str]


class PayrollRunListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    run_id: str
    period_start: date
    period_end: date
    pay_date: date | None = None
    status: str
    employees_paid: int


class PayrollRunSummaryOut(BaseModel):
    """The engine's totals for a whole run next to the official totals."""

    run_id: str
    employees: int
    official_employees: int
    gross_pay: Decimal
    official_gross_pay: Decimal
    total_deductions: Decimal
    official_total_deductions: Decimal
    net_pay: Decimal
    official_net_pay: Decimal
    employer_cost: Decimal
    official_employer_cost: Decimal
    matches_official: bool


# ======================================================================== Task 8: payslip
class PayslipLineOut(BaseModel):
    label: str
    amount: Decimal
    amount_display: str  # Indian grouping, e.g. 1,23,456.00


class PayslipEmployeeOut(BaseModel):
    employee_id: str
    name: str
    department: str
    role_title: str
    hire_date: date
    work_location: str | None = None


class PayslipDaysOut(BaseModel):
    calendar_days: int
    days_employed: int
    lop_days: Decimal
    payable_days: Decimal


class PayslipOut(BaseModel):
    company: str
    run_id: str
    period_label: str
    period_start: date
    period_end: date
    pay_date: date | None = None
    employee: PayslipEmployeeOut
    days: PayslipDaysOut
    earnings: list[PayslipLineOut]
    deductions: list[PayslipLineOut]
    gross_pay: Decimal
    gross_pay_display: str
    total_deductions: Decimal
    total_deductions_display: str
    net_pay: Decimal
    net_pay_display: str
    employer_contributions: list[PayslipLineOut]
    calculation_steps: list[str]
