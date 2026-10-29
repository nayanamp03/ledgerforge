
from decimal import Decimal

from app.services.payroll import (
    calculate_annual_tax,
    calculate_monthly_tds,
    calculate_esi,
    calculate_lop,
    calculate_overtime,
    calculate_pf,
    calculate_professional_tax,
)


def test_lop_uses_calendar_days():
    assert calculate_lop(Decimal("24041"), Decimal("0.5"), 30) == Decimal("400.68")


def test_overtime_is_capped_at_50_hours():
    result = calculate_overtime(Decimal("20800"), Decimal("60"), True)
    assert result == Decimal("10000.00")


def test_overtime_is_zero_for_ineligible_role():
    assert calculate_overtime(Decimal("30000"), Decimal("10"), False) == Decimal("0")


def test_pf_has_15000_wage_ceiling():
    assert calculate_pf(Decimal("20000")) == Decimal("1800.00")


def test_pf_can_be_disabled():
    assert calculate_pf(Decimal("10000"), applicable=False) == Decimal("0")


def test_employee_esi_applies_below_wage_limit():
    assert calculate_esi(Decimal("20000"), Decimal("21000"), True) == Decimal("150.00")


def test_esi_does_not_apply_above_wage_limit():
    assert calculate_esi(Decimal("20000"), Decimal("21000.01"), True) == Decimal("0")


def test_employer_esi_rate():
    assert calculate_esi(
        Decimal("20000"), Decimal("21000"), True, employer=True
    ) == Decimal("650.00")


def test_professional_tax_threshold():
    assert calculate_professional_tax(Decimal("24999.99")) == Decimal("0")
    assert calculate_professional_tax(Decimal("25000")) == Decimal("200")


def test_monthly_tds_spreads_remaining_tax():
    assert calculate_monthly_tds(
        Decimal("12000"), 6, Decimal("3000")
    ) == Decimal("1500.00")


def test_monthly_tds_never_goes_below_zero():
    assert calculate_monthly_tds(
        Decimal("1000"), 3, Decimal("1500")
    ) == Decimal("0.00")


def test_annual_tax_applies_standard_deduction_and_rebate():
    slabs = [
        {"income_from": 0, "income_to": 400000, "rate_percent": 0},
        {"income_from": 400000, "income_to": 800000, "rate_percent": 5},
        {"income_from": 800000, "income_to": 1200000, "rate_percent": 10},
        {"income_from": 1200000, "income_to": 1600000, "rate_percent": 15},
        {"income_from": 1600000, "income_to": None, "rate_percent": 20},
    ]

    assert calculate_annual_tax(
        Decimal("1000000"), slabs
    ) == Decimal("0.00")

def test_calculate_employee_month_from_db(db):
    from app.services.payroll import calculate_employee_month_from_db

    result = calculate_employee_month_from_db(
        db,
        employee_id="EMP-0002",
        month="2025-04",
    )

    assert result["employee_id"] == "EMP-0002"
    assert result["month"] == "2025-04"
    assert result["gross_pay"] > 0
    assert result["net_pay"] == (
        result["gross_pay"] - result["total_deductions"]
    )
    assert result["days_employed"] > 0

def test_payroll_api_returns_employee_payroll(client):
    response = client.get(
        "/payroll/employees/EMP-0002?month=2025-04"
    )

    assert response.status_code == 200
    data = response.json()
    assert data["employee_id"] == "EMP-0002"
    assert data["month"] == "2025-04"
    assert "gross_pay" in data
    assert "net_pay" in data


def test_payroll_api_rejects_invalid_month(client):
    response = client.get(
        "/payroll/employees/EMP-0002?month=2025-4"
    )

    assert response.status_code == 422

        