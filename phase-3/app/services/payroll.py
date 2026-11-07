"""The payroll calculation engine (Task 7 / LF-07). PURE FUNCTIONS: no database, no clock, no randomness.
The same input always gives the same output, so every number can be tested and explained.

Rules in plain English (rates come from statutory_rates, tax_slabs and tax_parameters, never hard-coded):

 1. Payable days     = days employed in the month - loss-of-pay (LOP) days.
 2. Earned pay       = each fixed component x payable days / calendar days, each rounded to 2 places, then added up.
                       (LOP is charged per CALENDAR day; half-day unpaid = 0.5 day.)
 3. Overtime         = only for overtime-eligible roles: hours (max 50) x (monthly fixed gross / 208) x 2.
 4. Variable pay     = bonus, incentive or spot award. NOT calculated here: HR approves it (an INPUT).
 5. Gross pay        = earned pay + overtime + variable pay.
 6. PF (employee)    = 12% of earned basic, where basic is capped at 15,000. The employer pays the same.
                       Fixed-term contract staff are outside PF and ESI (employees.pf_applicable = N).
 7. ESI              = only if the monthly fixed gross is 21,000 or less: employee 0.75%, employer 3.25% of gross pay.
 8. Professional tax = 200 a month when gross pay is 25,000 or more.
 9. TDS (income tax) = tax on the YEAR's fixed pay (12 x monthly fixed gross - standard deduction) through the slabs,
                       plus 4% cess, divided by 12 and reduced for LOP days, plus the extra tax caused by the variable pay.
                       Nothing is due while taxable income is within the rebate limit (with marginal relief just above it).
10. Other deductions = loans, advances: an INPUT.
11. Total deductions = PF + ESI + professional tax + TDS + other deductions.
12. Net pay          = gross pay - total deductions.
13. Employer cost    = gross pay + employer PF + employer ESI.

Money is Decimal. Every amount is rounded half-up to 2 places at the end of its own rule.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Mapping

ZERO = Decimal("0")
CENT = Decimal("0.01")
HUNDRED = Decimal("100")
COMPONENT_ORDER = ("BASIC", "HRA", "CONV", "MED", "SPECIAL")


def money(x: Decimal) -> Decimal:
    """Round half-up to 2 decimals (the convention of the official data)."""
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP)


# ------------------------------------------------------------------ rule books (loaded from the database)
@dataclass(frozen=True)
class Rates:
    # Task 14: NO default numbers. Every value is read from the statutory_rates table (see payroll_run.load_rules).
    pf_employee_rate: Decimal  # percent of basic
    pf_employer_rate: Decimal
    pf_wage_ceiling: Decimal
    esi_employee_rate: Decimal  # percent of gross
    esi_employer_rate: Decimal
    esi_wage_limit: Decimal
    pt_monthly: Decimal
    pt_gross_threshold: Decimal
    ot_multiplier: Decimal
    ot_monthly_cap_hours: Decimal
    working_hours_per_month: Decimal

    @classmethod
    def from_mapping(cls, values: Mapping[str, Decimal]) -> "Rates":
        v = {k: Decimal(str(x)) for k, x in values.items()}
        return cls(
            pf_employee_rate=v["PF_EMPLOYEE_RATE"], pf_employer_rate=v["PF_EMPLOYER_RATE"], pf_wage_ceiling=v["PF_WAGE_CEILING"],
            esi_employee_rate=v["ESI_EMPLOYEE_RATE"], esi_employer_rate=v["ESI_EMPLOYER_RATE"], esi_wage_limit=v["ESI_WAGE_LIMIT"],
            pt_monthly=v["PT_MONTHLY"], pt_gross_threshold=v["PT_GROSS_THRESHOLD"], ot_multiplier=v["OT_MULTIPLIER"],
            ot_monthly_cap_hours=v["OT_MONTHLY_CAP_HOURS"], working_hours_per_month=v["WORKING_HOURS_PER_MONTH"],
        )


@dataclass(frozen=True)
class Slab:
    income_from: Decimal
    income_to: Decimal | None  # None = no upper limit
    rate_percent: Decimal


@dataclass(frozen=True)
class TaxRules:
    """Slabs of ONE financial year plus the tax parameters."""

    # Task 14: NO default numbers. Slabs come from tax_slabs, the rest from tax_parameters, both dated.
    slabs: tuple[Slab, ...]
    standard_deduction: Decimal
    rebate_threshold: Decimal
    cess_percent: Decimal


# ------------------------------------------------------------------ input and output
@dataclass(frozen=True)
class PayrollInput:
    employee_id: str
    period_start: date
    period_end: date
    days_employed: int
    lop_days: Decimal
    components: Mapping[str, Decimal]  # monthly fixed pay per component: BASIC, HRA, CONV, MED, SPECIAL
    overtime_hours_logged: Decimal = ZERO
    overtime_eligible: bool = False
    variable_pay: Decimal = ZERO  # INPUT
    other_deductions: Decimal = ZERO  # INPUT
    statutory_applicable: bool = True  # False for fixed-term contract staff: no PF, no ESI

    @property
    def calendar_days(self) -> int:
        return (self.period_end - self.period_start).days + 1


@dataclass(frozen=True)
class PayrollResult:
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
    steps: tuple[str, ...] = field(default=(), compare=False)  # plain-English explanation of the figures
    tax_steps: tuple[str, ...] = field(default=(), compare=False)  # Task 14: how the TDS was reached (yearly tax -> monthly)


# ------------------------------------------------------------------ the rules, one function each
def payable_days(days_employed: int, lop_days: Decimal) -> Decimal:
    return Decimal(days_employed) - Decimal(lop_days)


def earned_components(components: Mapping[str, Decimal], payable: Decimal, calendar_days: int) -> dict[str, Decimal]:
    """Rule 2. Each component is rounded on its own, THEN added up (that is how the official data does it)."""
    return {name: money(Decimal(amount) * payable / Decimal(calendar_days)) for name, amount in components.items()}


def overtime(hours_logged: Decimal, eligible: bool, monthly_fixed_gross: Decimal, rates: Rates) -> tuple[Decimal, Decimal]:
    """Rule 3. Returns (hours paid, overtime pay)."""
    if not eligible or hours_logged <= 0:
        return ZERO, money(ZERO)
    hours = min(Decimal(hours_logged), rates.ot_monthly_cap_hours)
    hourly = Decimal(monthly_fixed_gross) / rates.working_hours_per_month
    return hours, money(hours * hourly * rates.ot_multiplier)


def provident_fund(earned_basic: Decimal, rates: Rates) -> tuple[Decimal, Decimal]:
    """Rule 6. Returns (employee PF, employer PF)."""
    base = min(Decimal(earned_basic), rates.pf_wage_ceiling)
    return money(base * rates.pf_employee_rate / HUNDRED), money(base * rates.pf_employer_rate / HUNDRED)


def esi(monthly_fixed_gross: Decimal, gross_pay: Decimal, rates: Rates) -> tuple[Decimal, Decimal]:
    """Rule 7. Returns (employee ESI, employer ESI)."""
    if Decimal(monthly_fixed_gross) > rates.esi_wage_limit:
        return money(ZERO), money(ZERO)
    return money(gross_pay * rates.esi_employee_rate / HUNDRED), money(gross_pay * rates.esi_employer_rate / HUNDRED)


def professional_tax(gross_pay: Decimal, rates: Rates) -> Decimal:
    """Rule 8."""
    return money(rates.pt_monthly) if Decimal(gross_pay) >= rates.pt_gross_threshold else ZERO


MONTHS_PER_YEAR = Decimal(12)  # a fact of the calendar, not a tax rule


@dataclass(frozen=True)
class TaxBreakdown:
    """Every step of the yearly tax, so it can be shown, explained and tested. Amounts are NOT rounded."""

    taxable_income: Decimal  # yearly pay - standard deduction (never below zero)
    slab_tax: Decimal  # tax from the slabs, before rebate and cess
    rebate: Decimal  # tax removed because taxable income is within the rebate limit
    marginal_relief: Decimal  # tax removed just above the limit so tax never exceeds the income above the limit
    tax_after_relief: Decimal
    cess: Decimal
    annual_tax: Decimal  # tax_after_relief + cess
    monthly_tax: Decimal  # annual_tax / 12


def annual_tax_breakdown(taxable_income: Decimal, tax: TaxRules) -> TaxBreakdown:
    """Annual taxable income -> slab tax -> rebate / marginal relief -> cess -> total -> divided by 12."""
    taxable = Decimal(taxable_income)
    slab_tax = ZERO
    for slab in tax.slabs:
        upper = slab.income_to if slab.income_to is not None else taxable
        if taxable > slab.income_from:
            slab_tax += (min(taxable, upper) - slab.income_from) * slab.rate_percent / HUNDRED
    rebate = marginal = ZERO
    if taxable <= tax.rebate_threshold:
        rebate = slab_tax  # rebate: no tax up to the threshold
    else:
        marginal = max(slab_tax - (taxable - tax.rebate_threshold), ZERO)  # never pay more than the income above the threshold
    after = slab_tax - rebate - marginal
    cess = after * tax.cess_percent / HUNDRED
    total = after + cess
    return TaxBreakdown(taxable, slab_tax, rebate, marginal, after, cess, total, total / MONTHS_PER_YEAR)


def annual_tax(taxable_income: Decimal, tax: TaxRules) -> Decimal:
    """Yearly tax including cess, NOT rounded (rounding happens once, on the monthly figure)."""
    return annual_tax_breakdown(taxable_income, tax).annual_tax


def annual_taxable_income(monthly_fixed_gross: Decimal, tax: TaxRules) -> Decimal:
    """12 x monthly fixed pay - standard deduction (never below zero)."""
    return max(Decimal(monthly_fixed_gross) * MONTHS_PER_YEAR - tax.standard_deduction, ZERO)


def monthly_tds(monthly_fixed_gross: Decimal, payable: Decimal, calendar_days: int, variable_pay: Decimal, tax: TaxRules) -> Decimal:
    """Rule 9."""
    taxable_year = annual_taxable_income(monthly_fixed_gross, tax)
    base = annual_tax(taxable_year, tax)
    regular = base / MONTHS_PER_YEAR * Decimal(payable) / Decimal(calendar_days)
    extra = annual_tax(taxable_year + Decimal(variable_pay), tax) - base if variable_pay > 0 else ZERO
    return money(regular) + money(extra)  # each part is rounded on its own, then added (matches the official data to the paisa)


# ------------------------------------------------------------------ the whole month
def calculate_employee_month(inp: PayrollInput, rates: Rates, tax: TaxRules) -> PayrollResult:
    cal = inp.calendar_days
    payable = payable_days(inp.days_employed, inp.lop_days)
    comps = {name: Decimal(inp.components.get(name, ZERO)) for name in COMPONENT_ORDER}
    monthly_gross = sum(comps.values(), ZERO)

    earned = earned_components(comps, payable, cal)
    earned_fixed = sum(earned.values(), ZERO)

    ot_hours, ot_pay = overtime(inp.overtime_hours_logged, inp.overtime_eligible, monthly_gross, rates)
    variable = money(inp.variable_pay)
    gross = earned_fixed + ot_pay + variable

    pf_emp, pf_er = provident_fund(earned["BASIC"], rates) if inp.statutory_applicable else (money(ZERO), money(ZERO))
    esi_emp, esi_er = esi(monthly_gross, gross, rates) if inp.statutory_applicable else (money(ZERO), money(ZERO))
    pt = professional_tax(gross, rates)
    tds = monthly_tds(monthly_gross, payable, cal, variable, tax)
    other = money(inp.other_deductions)
    bd = annual_tax_breakdown(annual_taxable_income(monthly_gross, tax), tax)
    tds_step = (
        f"TDS = {tds}: yearly taxable income {money(bd.taxable_income)} -> slab tax {money(bd.slab_tax)}, rebate {money(bd.rebate)}, "
        f"marginal relief {money(bd.marginal_relief)}, cess {money(bd.cess)} = {money(bd.annual_tax)} a year, / 12 = {money(bd.monthly_tax)} a month"
        f" (then adjusted for loss of pay and variable pay)"
    )

    total_ded = pf_emp + esi_emp + pt + tds + other
    net = gross - total_ded
    cost = gross + pf_er + esi_er

    steps = (
        f"Payable days = {inp.days_employed} employed - {inp.lop_days} loss of pay = {payable} of {cal} calendar days",
        f"Earned fixed pay = {earned_fixed} (monthly fixed gross {monthly_gross} x {payable}/{cal}, component by component)",
        f"Overtime = {ot_hours} hours -> {ot_pay}",
        f"Variable pay (approved input) = {variable}",
        f"Gross pay = {earned_fixed} + {ot_pay} + {variable} = {gross}",
        f"PF = {pf_emp} ({rates.pf_employee_rate.normalize():f}% of earned basic {earned['BASIC']}, capped at {money(rates.pf_wage_ceiling)})",
        f"ESI = {esi_emp}; professional tax = {pt}; TDS = {tds}; other deductions = {other}",
        f"Total deductions = {total_ded}; net pay = {gross} - {total_ded} = {net}",
    )
    return PayrollResult(
        employee_id=inp.employee_id, period_start=inp.period_start, period_end=inp.period_end, calendar_days=cal,
        days_employed=inp.days_employed, lop_days=Decimal(inp.lop_days), payable_days=payable, monthly_fixed_gross=monthly_gross,
        basic=earned["BASIC"], hra=earned["HRA"], conveyance=earned["CONV"], medical=earned["MED"], special_allowance=earned["SPECIAL"],
        earned_fixed_pay=earned_fixed, overtime_hours_paid=ot_hours, overtime_pay=ot_pay, variable_pay=variable, gross_pay=gross,
        pf_employee=pf_emp, esi_employee=esi_emp, professional_tax=pt, tds=tds, other_deductions=other,
        total_deductions=total_ded, net_pay=net, pf_employer=pf_er, esi_employer=esi_er, employer_cost=cost, steps=steps, tax_steps=(tds_step,),
    )
