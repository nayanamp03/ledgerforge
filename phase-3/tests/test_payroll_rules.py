"""Task 7: ONE small test per payroll rule, each from a real row of the official payroll_items data.
(Pure engine tests: the database is only used to read the rate tables.)"""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.services.payroll import (
    PayrollInput, Rates, calculate_employee_month, earned_components, esi, monthly_tds, overtime, payable_days,
    professional_tax, provident_fund,
)
from app.services.payroll_run import load_rules
from app.services.salary import split_monthly

D = Decimal


@pytest.fixture
def rules(db):
    return load_rules(db, "FY2025-26")  # (Rates, TaxRules) read from statutory_rates, tax_slabs, tax_parameters


def month(monthly_fixed_gross, *, days_employed=30, calendar=30, lop="0", ot_hours="0", ot_eligible=False, variable="0", other="0", statutory=True):
    """Build an input for a month of `calendar` days starting 1 April 2025. Components follow the Task 5 salary split."""
    parts = split_monthly(D(monthly_fixed_gross) * 12)
    return PayrollInput(
        employee_id="EMP-TEST", period_start=date(2025, 4, 1), period_end=date(2025, 4, 1) + timedelta(days=calendar - 1), days_employed=days_employed,
        lop_days=D(lop), components=parts, overtime_hours_logged=D(ot_hours), overtime_eligible=ot_eligible,
        variable_pay=D(variable), other_deductions=D(other), statutory_applicable=statutory,
    )


# ---------------------------------------------------------------- 1. payable days
def test_rule_payable_days():
    assert payable_days(30, D("2")) == 28  # EMP-0097, April 2025: 30 employed, 2 loss of pay
    assert payable_days(7, D("0")) == 7  # EMP-0319, joined mid-April
    assert payable_days(31, D("0.5")) == D("30.5")  # EMP-0002, May 2025: half-day unpaid


# ---------------------------------------------------------------- 2. earned pay
def test_rule_each_component_is_rounded_then_added_up():
    # EMP-0097, April 2025: 25,622 a month, 28 of 30 days. Rounding the TOTAL would give 23,913.87; the official figure is 23,913.86.
    comps = {"BASIC": D(10249), "HRA": D(5124), "CONV": D(1600), "MED": D(1250), "SPECIAL": D(7399)}
    earned = earned_components(comps, D(28), 30)
    assert earned["BASIC"] == D("9565.73")
    assert sum(earned.values()) == D("23913.86")


def test_rule_loss_of_pay_is_charged_per_calendar_day(rules):
    rates, tax = rules
    r = calculate_employee_month(month(144460, days_employed=31, calendar=31, lop="0.5"), rates, tax)  # EMP-0002, May 2025
    assert r.payable_days == D("30.5") and r.earned_fixed_pay == D("142130.00") and r.basic == D("56852.00")


# ---------------------------------------------------------------- 3. overtime
def test_rule_overtime_is_hours_x_hourly_rate_x_2(rules):
    rates, _ = rules
    hours, pay = overtime(D("1.5"), True, D(24041), rates)  # EMP-0011, April 2025
    assert (hours, pay) == (D("1.5"), D("346.75"))


def test_rule_overtime_is_capped_at_50_hours_and_only_for_eligible_roles(rules):
    rates, _ = rules
    assert overtime(D(80), True, D(24041), rates)[0] == 50
    assert overtime(D(10), False, D(24041), rates) == (D(0), D("0.00"))


# ---------------------------------------------------------------- 6. provident fund
def test_rule_pf_is_12_percent_of_basic_capped_at_15000(rules):
    rates, _ = rules
    assert provident_fund(D("9455.73"), rates) == (D("1134.69"), D("1134.69"))  # EMP-0011, below the cap
    assert provident_fund(D("57784.00"), rates) == (D("1800.00"), D("1800.00"))  # EMP-0002, capped


def test_rule_contract_staff_pay_no_pf_and_no_esi(rules):
    rates, tax = rules
    r = calculate_employee_month(month(18241, ot_hours="4", ot_eligible=True, variable="4377.84", statutory=False), rates, tax)  # EMP-0089
    assert r.pf_employee == r.pf_employer == r.esi_employee == r.esi_employer == 0
    assert r.gross_pay == D("23320.42") and r.net_pay == D("23320.42") and r.professional_tax == 0  # below 25,000 too


# ---------------------------------------------------------------- 7. ESI
def test_rule_esi_for_low_fixed_pay(rules):
    rates, _ = rules
    assert esi(D(19383), D("31527.20"), rates) == (D("236.45"), D("1024.63"))  # EMP-0131, April 2025


def test_rule_no_esi_above_the_wage_limit(rules):
    rates, _ = rules
    assert esi(D(21000), D(30000), rates)[0] > 0  # exactly at the limit still pays
    assert esi(D(21001), D(30000), rates) == (D(0), D(0))


# ---------------------------------------------------------------- 8. professional tax
def test_rule_professional_tax_boundary(rules):
    rates, _ = rules
    assert professional_tax(D("24999.99"), rates) == 0
    assert professional_tax(D("25000.00"), rates) == 200
    assert professional_tax(D("25003.90"), rates) == 200  # EMP-0041, January 2026


# ---------------------------------------------------------------- 9. TDS
def test_rule_tds_on_regular_pay(rules):
    rates, tax = rules
    assert monthly_tds(D(144460), D(30), 30, D(0), tax) == D("11414.35")  # EMP-0002, a month with no loss of pay


def test_rule_tds_is_reduced_for_loss_of_pay(rules):
    _, tax = rules
    assert monthly_tds(D(144460), D("30.5"), 31, D(0), tax) == D("11230.24")  # EMP-0002, May 2025


def test_rule_tds_on_variable_pay_is_taxed_at_the_top_slab(rules):
    _, tax = rules
    assert monthly_tds(D(144460), D(30), 30, D("34670.40"), tax) == D("18625.79")  # EMP-0002, April 2025 bonus


def test_rule_tds_with_loss_of_pay_and_bonus_together(rules):
    _, tax = rules
    assert monthly_tds(D(144460), D(30), 31, D(10000), tax) == D("13126.14")  # EMP-0002, October 2025


def test_rule_no_tds_up_to_the_rebate_limit_and_marginal_relief_just_above(rules):
    _, tax = rules
    assert monthly_tds(D(105907), D(30), 30, D(0), tax) == 0  # EMP-0459: taxable 1,195,884, inside the rebate
    assert monthly_tds(D(107479), D(30), 30, D(0), tax) == D("1278.16")  # EMP-0542: a little above, marginal relief applies
    assert monthly_tds(D(91251), D(30), 30, D(0), tax) == 0  # EMP-0046


# ---------------------------------------------------------------- 10 to 13. putting it together
def test_gross_to_net_for_a_full_row(rules):
    rates, tax = rules
    r = calculate_employee_month(month(24041, lop="0.5", calendar=30, ot_hours="1.5", ot_eligible=True, variable="12982.14"), rates, tax)
    assert (r.earned_fixed_pay, r.overtime_pay, r.variable_pay, r.gross_pay) == (D("23640.32"), D("346.75"), D("12982.14"), D("36969.21"))
    assert (r.pf_employee, r.professional_tax, r.tds, r.total_deductions, r.net_pay) == (D("1134.69"), D("200.00"), D("0.00"), D("1334.69"), D("35634.52"))
    assert r.employer_cost == r.gross_pay + r.pf_employer + r.esi_employer == D("38103.90")


def test_other_deductions_are_taken_as_given(rules):
    rates, tax = rules
    r = calculate_employee_month(month(24041, other="3000"), rates, tax)
    assert r.other_deductions == 3000
    assert r.total_deductions == r.pf_employee + r.esi_employee + r.professional_tax + r.tds + 3000
    assert r.net_pay == r.gross_pay - r.total_deductions


def test_same_input_always_gives_the_same_output(rules):
    rates, tax = rules
    inp = month(60000, lop="1", variable="5000")
    assert calculate_employee_month(inp, rates, tax) == calculate_employee_month(inp, rates, tax)


def test_the_explanation_lists_every_step(rules):
    rates, tax = rules
    steps = calculate_employee_month(month(60000), rates, tax).steps
    assert len(steps) == 8 and steps[0].startswith("Payable days") and steps[-1].startswith("Total deductions")


# ---------------------------------------------------------------- Decimal, not float
def test_why_money_is_decimal_not_float():
    assert 0.1 + 0.2 != 0.3  # float: 0.30000000000000004
    assert 0.1 + 0.2 == pytest.approx(0.3)
    assert D("0.1") + D("0.2") == D("0.3")  # Decimal: exact
    assert round(2.675, 2) == 2.67  # float rounds a "2.675" DOWN because it is really 2.67499999...
    assert D("2.675").quantize(D("0.01"), rounding="ROUND_HALF_UP") == D("2.68")
