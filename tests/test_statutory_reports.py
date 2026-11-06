"""Task 14: PF, ESI and TDS reports. Their totals must equal the payroll sums and the ledger."""
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models import PayrollItem, PayrollRun
from app.services import statutory_reports as svc

D = Decimal
RUN = "PR-2025-04"


def payroll_sum(db, run, column):
    return D(str(db.scalar(select(func.sum(column)).where(PayrollItem.run_id == run)))).quantize(D("0.01"))


def test_pf_report_totals_equal_payroll(db):
    r = svc.pf_report(db, RUN)
    assert r["totals"]["employee_share"] == payroll_sum(db, RUN, PayrollItem.pf_employee)
    assert r["totals"]["employer_share"] == payroll_sum(db, RUN, PayrollItem.pf_employer)
    assert r["totals"]["total"] == r["totals"]["employee_share"] + r["totals"]["employer_share"]
    assert all(row["pf_wage"] <= D("15000") for row in r["rows"])  # the PF wage ceiling


def test_esi_report_lists_only_covered_employees(db):
    r = svc.esi_report(db, RUN)
    assert r["employees"] > 0 and r["totals"]["employee_share"] == payroll_sum(db, RUN, PayrollItem.esi_employee)
    assert r["totals"]["employer_share"] == payroll_sum(db, RUN, PayrollItem.esi_employer)
    assert all(row["employee_share"] > 0 or row["employer_share"] > 0 for row in r["rows"])


def test_tds_report_total_equals_payroll(db):
    r = svc.tds_report(db, RUN)
    assert r["totals"]["tds"] == payroll_sum(db, RUN, PayrollItem.tds)
    assert r["employees"] == len(r["rows"]) and all(row["tds"] > 0 for row in r["rows"])


@pytest.mark.parametrize("run", [RUN, "PR-2026-03", "PR-2026-09"])
def test_every_total_matches_payroll_and_ledger(db, run):
    rec = svc.reconcile(db, run)
    assert rec["all_ok"], rec
    assert {c["ledger_account"] for c in rec["checks"]} == {"2110", "2120", "2130", "2140", "payroll_runs"}
    assert all(c["ledger_amount"] is not None for c in rec["checks"])  # every run is posted, so the ledger side was really compared


def test_all_runs_reconcile(db):
    rec = svc.reconcile_all(db)
    assert rec["runs"] == len(db.scalars(select(PayrollRun)).all()) and rec["all_ok"] and rec["failing_runs"] == []


def test_reconcile_catches_a_wrong_total(db):
    item = db.scalar(select(PayrollItem).where(PayrollItem.run_id == RUN, PayrollItem.tds > 0))
    item.tds += D("1.00")  # someone edits one payroll row
    db.commit()
    rec = svc.reconcile(db, RUN)
    tds = next(c for c in rec["checks"] if c["check"] == "TDS")
    assert not rec["all_ok"] and not tds["ok"] and tds["payroll_sum"] - tds["ledger_amount"] == D("1.00")


def test_csv_export_has_a_total_row(client, auth_headers):
    r = client.get(f"/reports/statutory/{RUN}/pf", params={"format": "csv"}, headers=auth_headers("ACCOUNTANT"))
    lines = r.text.strip().splitlines()
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert lines[0].startswith("employee_id,employee_name") and lines[-1].startswith("TOTAL")


def test_report_endpoints_and_roles(client, auth_headers):
    for kind in ("pf", "esi", "tds"):
        assert client.get(f"/reports/statutory/{RUN}/{kind}", headers=auth_headers("HR")).status_code == 200
    assert client.get(f"/reports/statutory/{RUN}/reconciliation", headers=auth_headers("ACCOUNTANT")).json()["all_ok"] is True
    assert client.get("/reports/statutory/reconciliation", headers=auth_headers("ADMIN")).json()["all_ok"] is True
    assert client.get(f"/reports/statutory/{RUN}/pf", headers=auth_headers("EMPLOYEE", "EMP-0002")).status_code == 403
    assert client.get(f"/reports/statutory/{RUN}/pf").status_code == 401
    assert client.get("/reports/statutory/PR-1999-01/pf", headers=auth_headers("HR")).status_code == 404
    assert client.get(f"/reports/statutory/{RUN}/gst", headers=auth_headers("HR")).status_code == 422


def test_a_tax_rule_change_does_not_change_a_past_report(client, auth_headers, db):
    before = svc.tds_report(db, "PR-2026-09")["totals"]["tds"]
    body = {"effective_from": "2026-10-01", "rate_percent": "20", "reason": "Budget change"}
    assert client.put("/tax/slabs/TS-010", json=body, headers=auth_headers("ADMIN")).status_code == 200
    db.expire_all()
    assert svc.tds_report(db, "PR-2026-09")["totals"]["tds"] == before
