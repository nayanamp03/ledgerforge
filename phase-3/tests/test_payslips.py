"""Task 8: payslip data, PDF, Indian number format and ownership checks."""
import io
from decimal import Decimal

import pytest
from pypdf import PdfReader
from sqlalchemy import select

from app.models import PayrollItem
from app.services.payslip import format_inr

THREE = [
    ("EMP-0002", "PR-2025-04"),
    ("EMP-0011", "PR-2025-04"),
    ("EMP-0097", "PR-2025-04"),
]

def pdf_text(content: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(content)).pages)


# ---------------------------------------------------------------- Indian number format
@pytest.mark.parametrize("value, shown", [
    (0, "0.00"), (5, "5.00"), (999, "999.00"), (1000, "1,000.00"), (12345.6, "12,345.60"), (99999, "99,999.00"),
    (100000, "1,00,000.00"), (123456, "1,23,456.00"), (1234567.5, "12,34,567.50"), ("46035111.16", "4,60,35,111.16"), (-98765432.1, "-9,87,65,432.10"),
])
def test_indian_number_format(value, shown):
    assert format_inr(value) == shown


# ---------------------------------------------------------------- totals equal the official data
@pytest.mark.parametrize("employee_id, run_id", THREE)
def test_payslip_totals_equal_the_official_payroll_item(
    client, db, auth_headers, employee_id, run_id
):
    off = db.scalar(select(PayrollItem).where(PayrollItem.employee_id == employee_id, PayrollItem.run_id == run_id))
    slip = client.get(
    f"/payslips/{employee_id}/{run_id}",
    headers=auth_headers("HR"),
).json()
    assert Decimal(slip["gross_pay"]) == off.gross_pay
    assert Decimal(slip["total_deductions"]) == off.total_deductions
    assert Decimal(slip["net_pay"]) == off.net_pay
    assert slip["net_pay_display"] == format_inr(off.net_pay)
    # the lines add up to the totals
    assert sum(Decimal(x["amount"]) for x in slip["earnings"]) == off.gross_pay
    assert sum(Decimal(x["amount"]) for x in slip["deductions"]) == off.total_deductions
    assert Decimal(slip["gross_pay"]) - Decimal(slip["total_deductions"]) == Decimal(slip["net_pay"])


def test_payslip_content(client, auth_headers):
    slip = client.get(
    "/payslips/EMP-0011/PR-2025-04",
    headers=auth_headers("HR"),
).json()
    assert slip["company"] == "Zenith Nova Technologies Pvt Ltd" and slip["period_label"] == "April 2025"
    assert slip["employee"]["employee_id"] == "EMP-0011" and slip["employee"]["name"] and slip["employee"]["department"]
    assert slip["days"]["payable_days"] in ("29.5", "29.50") and slip["pay_date"] == "2025-05-01"
    labels = [x["label"] for x in slip["earnings"]]
    assert any(l.startswith("Overtime (1.5 hours)") for l in labels) and any(l.startswith("Variable pay") for l in labels)
    assert [x["amount_display"] for x in slip["earnings"] if x["label"] == "Basic"] == ["9,455.73"]
    assert len(slip["calculation_steps"]) == 8


# ---------------------------------------------------------------- the PDF
@pytest.mark.parametrize("employee_id, run_id", THREE)
def test_pdf_opens_and_shows_the_same_totals(
    client, db, auth_headers, employee_id, run_id
):
    off = db.scalar(select(PayrollItem).where(PayrollItem.employee_id == employee_id, PayrollItem.run_id == run_id))
    r = client.get(
    f"/payslips/{employee_id}/{run_id}/pdf",
    headers=auth_headers("HR"),
)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
    text = pdf_text(r.content)
    for shown in (format_inr(off.net_pay), format_inr(off.gross_pay), format_inr(off.total_deductions)):
        assert shown in text, shown
    assert "NET PAY" in text and employee_id in text and "April 2025" in text


def test_pdf_is_one_page_and_has_a_filename(client, auth_headers):
    r = client.get(
    "/payslips/EMP-0002/PR-2025-04/pdf",
    headers=auth_headers("HR"),
)
    assert len(PdfReader(io.BytesIO(r.content)).pages) == 1
    assert "payslip_EMP-0002_PR-2025-04.pdf" in r.headers["content-disposition"]


# ---------------------------------------------------------------- who may see a payslip
def test_owner_and_hr_may_read_it(client, auth_headers):
    assert client.get(
        "/payslips/EMP-0002/PR-2025-04",
        headers=auth_headers("EMPLOYEE", "EMP-0002"),
    ).status_code == 200

    assert client.get(
        "/payslips/EMP-0002/PR-2025-04",
        headers=auth_headers("HR"),
    ).status_code == 200

    assert client.get(
        "/payslips/EMP-0002/PR-2025-04",
        headers=auth_headers("ADMIN"),
    ).status_code == 200

    assert client.get(
        "/payslips/EMP-0002/PR-2025-04/pdf",
        headers=auth_headers("EMPLOYEE", "EMP-0002"),
    ).status_code == 200
    

def test_a_stranger_is_refused(client, auth_headers):
    r = client.get(
        "/payslips/EMP-0002/PR-2025-04",
        headers=auth_headers("EMPLOYEE", "EMP-0004"),
    )
    assert r.status_code == 403
    assert "net_pay" not in r.text

    assert client.get(
        "/payslips/EMP-0002/PR-2025-04/pdf",
        headers=auth_headers("EMPLOYEE", "EMP-0004"),
    ).status_code == 403

def test_nobody_at_all_is_refused(client):
    url = "/payslips/EMP-0002/PR-2025-04"

    # No authentication token
    assert client.get(url).status_code == 401

    # Invalid JWT
    assert client.get(
        url,
        headers={"Authorization": "Bearer invalid-token"},
    ).status_code == 401

    # Old role headers must not authenticate anyone
    assert client.get(
        url,
        headers={"X-Role": "HR"},
    ).status_code == 401

def test_ownership_is_checked_before_anything_else_is_revealed(
    client, auth_headers
):
    # a stranger asking for a run or employee that does not exist still gets 403, not a hint about what exists
    assert client.get(
        "/payslips/EMP-0002/PR-1999-01",
        headers=auth_headers("EMPLOYEE", "EMP-0004"),
    ).status_code == 403


def test_payslip_404s(client, auth_headers):
    assert client.get(
        "/payslips/EMP-9999/PR-2025-04",
        headers=auth_headers("HR"),
    ).status_code == 404

    assert client.get(
        "/payslips/EMP-0002/PR-1999-01",
        headers=auth_headers("HR"),
    ).status_code == 404

    assert client.get(
        "/payslips/EMP-0319/PR-2025-04",
        headers=auth_headers("HR"),
    ).status_code == 200
