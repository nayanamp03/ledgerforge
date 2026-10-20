"""One SQLAlchemy model per table.

Task 2 (LF-02): Department, Role, Employee, EmployeeAssignment
Task 5 (LF-05): SalaryComponent, SalaryRevision, SalaryStructure  (added below)

Money is ALWAYS Numeric/Decimal, never float.
"""
from datetime import date
from decimal import Decimal

from sqlalchemy import Date, ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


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
