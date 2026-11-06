"""Task 7: the engine against the official answer key (payroll_items), and the payroll API."""
from decimal import Decimal

from sqlalchemy import select

from app.models import PayrollItem, PayrollRun
from app.services.payroll_run import calculate_run

FIELDS = [
    "calendar_days", "days_employed", "lop_days", "payable_days", "monthly_fixed_gross", "basic", "hra", "conveyance", "medical",
    "special_allowance", "earned_fixed_pay", "overtime_hours_paid", "overtime_pay", "variable_pay", "gross_pay", "pf_employee",
    "esi_employee", "professional_tax", "tds", "other_deductions", "total_deductions", "net_pay", "pf_employer", "esi_employer", "employer_cost",
]

def all_results(db):
    out = {}
    for run in db.scalars(select(PayrollRun).order_by(PayrollRun.run_id)):
        for _role, r in calculate_run(db, run.run_id):
            out[(run.run_id, r.employee_id)] = r
    return out


def test_engine_matches_every_official_row_to_the_paisa(db):
    official = {(i.run_id, i.employee_id): i for i in db.scalars(select(PayrollItem))}
    mine = all_results(db)
    assert len(official) == 7340
    assert set(mine) == set(official)  # nobody missing, nobody extra
    wrong = [(k, f, getattr(mine[k], f), getattr(official[k], f)) for k in official for f in FIELDS
             if Decimal(str(getattr(mine[k], f))) != Decimal(str(getattr(official[k], f)))]
    assert wrong == [], f"{len(wrong)} field mismatches, first: {wrong[:3]}"


def test_totals_of_every_run_equal_the_official_run_totals(db):
    mine = all_results(db)
    for run in db.scalars(select(PayrollRun)):
        rows = [r for (rid, _e), r in mine.items() if rid == run.run_id]
        assert len(rows) == run.employees_paid, run.run_id
        assert sum(r.gross_pay for r in rows) == run.total_gross, run.run_id
        assert sum(r.total_deductions for r in rows) == run.total_deductions, run.run_id
        assert sum(r.net_pay for r in rows) == run.total_net, run.run_id
        assert sum(r.employer_cost for r in rows) == run.total_employer_cost, run.run_id


def test_net_pay_is_gross_minus_deductions_everywhere(db):
    for r in all_results(db).values():
        assert r.net_pay == r.gross_pay - r.total_deductions
        assert r.total_deductions == r.pf_employee + r.esi_employee + r.professional_tax + r.tds + r.other_deductions
        assert all(isinstance(getattr(r, f), Decimal) for f in FIELDS if f not in ("calendar_days", "days_employed"))


def test_engine_never_reads_the_answer_key(db):
    """Delete the official items: the engine must still give the same answers (it only needs structures, attendance and inputs)."""
    before = all_results(db)["PR-2025-04", "EMP-0002"]
    db.query(PayrollItem).delete()
    db.commit()
    assert all_results(db)["PR-2025-04", "EMP-0002"] == before


# ---------------------------------------------------------------- API
def test_payroll_endpoints_need_hr(client, auth_headers):
    assert client.get("/payroll/runs").status_code == 401

    assert client.get(
        "/payroll/runs",
        headers=auth_headers("EMPLOYEE", "EMP-0002"),
    ).status_code == 403

    assert client.get(
        "/payroll/runs",
        headers=auth_headers("HR"),
    ).status_code == 200

def test_runs_list(client, auth_headers):
    runs = client.get(
    "/payroll/runs",
    headers=auth_headers("HR"),
).json()
    assert len(runs) == 18 and runs[0]["run_id"] == "PR-2025-04" and runs[-1]["run_id"] == "PR-2026-09"


def test_run_summary_equals_official_totals(client, auth_headers):
    s = client.get(
    "/payroll/runs/PR-2025-04/summary",
    headers=auth_headers("HR"),
).json()
    assert s["employees"] == s["official_employees"] == 386 and s["matches_official"] is True
    assert Decimal(s["net_pay"]) == Decimal(s["official_net_pay"]) == Decimal("46035111.16")
    assert client.get(
        "/payroll/runs/PR-1999-01/summary",
        headers=auth_headers("HR"),
    ).status_code == 404


def test_one_employee_month_with_explanation(client, auth_headers):
    r = client.get(
    "/payroll/EMP-0002/PR-2025-04",
    headers=auth_headers("HR"),
).json()
    assert Decimal(r["tds"]) == Decimal("18625.79") and Decimal(r["net_pay"]) == Decimal("158504.61")
    assert Decimal(r["variable_pay"]) == Decimal("34670.40") and len(r["explanation"]) == 8


def test_part_month_joiner_is_paid_only_for_days_employed(client, auth_headers):
    r = client.get(
    "/payroll/EMP-0319/PR-2025-04",
    headers=auth_headers("HR"),
).json()  # joined during April 2025
    assert r["days_employed"] == 7 and Decimal(r["payable_days"]) == 7 and Decimal(r["earned_fixed_pay"]) == Decimal("8783.60")


def test_payroll_404s(client, auth_headers):
    assert client.get(
        "/payroll/EMP-9999/PR-2025-04",
        headers=auth_headers("HR"),
    ).status_code == 404

    assert client.get(
        "/payroll/EMP-0002/PR-1999-01",
        headers=auth_headers("HR"),
    ).status_code == 404

    assert client.get(
        "/payroll/EMP-0319/PR-2025-03",
        headers=auth_headers("HR"),
    ).status_code == 404