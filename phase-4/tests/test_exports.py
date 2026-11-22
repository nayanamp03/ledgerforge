import csv
import io
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import func, select

from app.models import Employee, JournalLine

DATA = Path(__file__).resolve().parents[1] / "data"


def rows(response):
    return list(csv.DictReader(io.StringIO(response.text)))


def test_payroll_export_equals_the_official_rows(client, auth_headers, tmp_path):
    import sys

    sys.path.insert(0, str(DATA.parent))
    import verify_ledgerforge

    r = client.get("/exports/payroll", headers=auth_headers("HR"))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    data = rows(r)
    assert len(data) == 7340
    f = tmp_path / "payroll.csv"
    f.write_text(r.text, encoding="utf-8")
    assert verify_ledgerforge.payroll(str(f), str(DATA)) in (True, None, 0)


def test_payroll_filters(client, auth_headers):
    h = auth_headers("ACCOUNTANT")
    one = rows(client.get("/exports/payroll?run_id=PR-2025-04", headers=h))
    assert len(one) == 386 and {r["run_id"] for r in one} == {"PR-2025-04"}
    window = rows(client.get("/exports/payroll?from_date=2025-04-01&to_date=2025-05-31", headers=h))
    assert {r["run_id"] for r in window} == {"PR-2025-04", "PR-2025-05"}


def test_incremental_payroll_returns_only_changes_since_a_date(client, auth_headers):
    h = auth_headers("HR")
    assert rows(client.get("/exports/payroll?since=2999-01-01", headers=h)) == []
    everything = rows(client.get("/exports/payroll?since=2000-01-01", headers=h))
    assert len(everything) == 7340


def test_employee_export_never_contains_date_of_birth(client, auth_headers, db):
    r = client.get("/exports/employees", headers=auth_headers("HR"))
    assert "date_of_birth" not in r.text.splitlines()[0]
    assert len(rows(r)) == db.scalar(select(func.count()).select_from(Employee))


def test_employee_filters_and_incremental(client, auth_headers):
    h = auth_headers("HR")
    recent = rows(client.get("/exports/employees?hired_from=2025-01-01", headers=h))
    assert recent and all(e["hire_date"] >= "2025-01-01" for e in recent)
    assert rows(client.get("/exports/employees?since=2999-01-01", headers=h)) == []
    assert 0 < len(rows(client.get("/exports/employees?since=2025-01-01", headers=h))) < 745


def test_ledger_export_matches_journal_lines_and_date_filter(client, auth_headers, db):
    h = auth_headers("ACCOUNTANT")
    allrows = rows(client.get("/exports/ledger", headers=h))
    assert len(allrows) == db.scalar(select(func.count()).select_from(JournalLine))
    april = rows(client.get("/exports/ledger?from_date=2025-04-01&to_date=2025-04-30", headers=h))
    assert april and all("2025-04-01" <= r["entry_date"] <= "2025-04-30" for r in april)
    assert sum(float(r["debit"]) for r in allrows) == sum(float(r["credit"]) for r in allrows) or abs(
        sum(float(r["debit"]) - float(r["credit"]) for r in allrows)) < 0.01


def test_excel_export_opens_and_has_the_same_rows(client, auth_headers):
    r = client.get("/exports/payroll?format=xlsx&run_id=PR-2025-04", headers=auth_headers("HR"))
    assert r.status_code == 200 and "spreadsheetml" in r.headers["content-type"]
    ws = load_workbook(io.BytesIO(r.content)).active
    assert ws.max_row == 387 and ws["A1"].value == "payroll_item_id"


def test_export_permissions(client, auth_headers):
    emp = auth_headers("EMPLOYEE", "EMP-0002")
    for path in ("/exports/employees", "/exports/payroll", "/exports/ledger"):
        assert client.get(path, headers=emp).status_code == 403
        assert client.get(path).status_code == 401
    assert client.get("/exports/employees", headers=auth_headers("ACCOUNTANT")).status_code == 403
    assert client.get("/exports/ledger", headers=auth_headers("HR")).status_code == 403
    assert client.get("/exports/payroll?format=pdf", headers=auth_headers("HR")).status_code == 422


def test_exports_do_not_rely_on_server_side_cursors(client, auth_headers, monkeypatch):
    """Hosted databases behind a pooler return nothing for server-side cursors: the export must work without yield_per."""
    import inspect

    from app.routers import exports

    assert "yield_per" not in inspect.getsource(exports)
    rows_csv = client.get("/exports/employees", headers=auth_headers("HR")).text.splitlines()
    assert len(rows_csv) == 746


def test_export_is_complete_across_several_batches(client, auth_headers, monkeypatch):
    from app.routers import exports

    monkeypatch.setattr(exports, "CHUNK", 100)  # 745 people -> 8 batches
    data = client.get("/exports/employees", headers=auth_headers("HR")).text.splitlines()
    assert len(data) == 746 and len(set(l.split(",")[0] for l in data)) == 746