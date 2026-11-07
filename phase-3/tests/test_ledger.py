"""Task 9: the double-entry ledger."""
import calendar
from datetime import date
from decimal import Decimal
from sqlalchemy.exc import IntegrityError

import pytest
from sqlalchemy import delete, func, select, text

from app.errors import BusinessRuleError
from app.models import JournalEntry, JournalLine
from app.services import ledger

D = Decimal


def count_entries(db):
    return db.scalar(select(func.count()).select_from(JournalEntry))


def entry_body(lines, when="2026-10-05", description="Test entry"):
    return {"entry_date": when, "description": description, "lines": lines}


GOOD = [{"account_code": "1001", "debit": "5000.00"}, {"account_code": "4001", "credit": "5000.00"}]


# ---------------------------------------------------------------- an entry must balance
def test_unbalanced_entry_is_refused_with_a_clear_message_and_nothing_is_posted(client, db, auth_headers):
    before = count_entries(db)
    r = client.post("/ledger/entries", json=entry_body([{"account_code": "1001", "debit": "1000"}, {"account_code": "4001", "credit": "900"}]), headers=auth_headers("ACCOUNTANT"))
    assert r.status_code == 422
    assert r.json()["detail"] == "Entry does not balance: debits 1,000.00 but credits 900.00 (difference 100.00). Nothing was posted."
    db.expire_all()
    assert count_entries(db) == before


@pytest.mark.parametrize("lines, fragment", [
    ([{"account_code": "1001", "debit": "100"}], None),  # one line only: schema needs 2
    ([{"account_code": "1001", "debit": "100", "credit": "100"}, {"account_code": "4001", "credit": "0"}], "EITHER a debit OR a credit"),
    ([{"account_code": "1001", "debit": "0"}, {"account_code": "4001", "credit": "0"}], "EITHER a debit OR a credit"),
    ([{"account_code": "9999", "debit": "100"}, {"account_code": "4001", "credit": "100"}], "unknown account 9999"),
    ([{"account_code": "1000", "debit": "100"}, {"account_code": "4001", "credit": "100"}], "group account"),
    ([{"account_code": "1001", "debit": "100", "cost_center": "D99"}, {"account_code": "4001", "credit": "100"}], "unknown cost centre"),
])
def test_bad_lines_are_refused(client, auth_headers, lines, fragment):
    r = client.post("/ledger/entries", json=entry_body(lines), headers=auth_headers("ACCOUNTANT"))
    assert r.status_code == 422
    if fragment:
        assert fragment in r.text


def test_negative_amounts_and_three_decimals_are_refused(client, auth_headers):
    assert client.post("/ledger/entries", json=entry_body([{"account_code": "1001", "debit": "-5"}, {"account_code": "4001", "credit": "-5"}]), headers=auth_headers("ACCOUNTANT")).status_code == 422
    assert client.post("/ledger/entries", json=entry_body([{"account_code": "1001", "debit": "10.005"}, {"account_code": "4001", "credit": "10.005"}]), headers=auth_headers("ACCOUNTANT")).status_code == 422


def test_balanced_entry_is_posted(client, db, auth_headers):
    r = client.post("/ledger/entries", json=entry_body(GOOD, "2026-10-05", "Cash sale"), headers=auth_headers("ACCOUNTANT"))
    assert r.status_code == 201, r.text
    e = r.json()
    assert e["entry_id"] == "JE-002525" and e["status"] == "POSTED" and e["source_type"] == "MANUAL" and e["source_id"] == "MJ-0003"
    assert e["posting_period"] == "2026-10" and e["financial_year"] == "2026-27"
    assert D(e["total_debit"]) == D(e["total_credit"]) == D("5000.00") and len(e["lines"]) == 2
    assert client.get("/ledger/entries/JE-002525", headers=auth_headers("ACCOUNTANT")).json()["description"] == "Cash sale"


# ---------------------------------------------------------------- posted entries are read-only
def test_posted_entry_cannot_be_edited_or_deleted_through_the_model(db):
    entry = db.get(JournalEntry, "JE-000105")
    entry.description = "tampered"
    with pytest.raises(BusinessRuleError, match="read-only"):
        db.flush()
    db.rollback()
    line = db.scalars(select(JournalLine).where(JournalLine.entry_id == "JE-000105")).first()
    line.debit = D("1.00")
    with pytest.raises(BusinessRuleError, match="read-only"):
        db.flush()
    db.rollback()
    db.delete(db.get(JournalEntry, "JE-000105"))
    with pytest.raises(BusinessRuleError, match="read-only"):
        db.flush()


def test_edit_and_delete_endpoints_refuse_and_point_to_the_reversal(client, db, auth_headers):
    for method in ("patch", "put", "delete"):
        r = getattr(client, method)("/ledger/entries/JE-000105", headers=auth_headers("ACCOUNTANT"), **({"json": {}} if method != "delete" else {}))
        assert r.status_code == 409 and "reversal" in r.json()["detail"]
    assert db.get(JournalEntry, "JE-000105") is not None


# ---------------------------------------------------------------- corrections are reversals
def test_reversal_mirrors_the_entry_and_restores_the_balance(client, auth_headers):
    before = client.get("/ledger/accounts/1001/balance", headers=auth_headers("ACCOUNTANT")).json()["balance"]
    original = client.post("/ledger/entries", json=entry_body(GOOD), headers=auth_headers("ACCOUNTANT")).json()
    assert D(client.get("/ledger/accounts/1001/balance", headers=auth_headers("ACCOUNTANT")).json()["balance"]) == D(before) + 5000
    rev = client.post(f"/ledger/entries/{original['entry_id']}/reverse", json={"reason": "Posted twice by mistake"}, headers=auth_headers("ACCOUNTANT"))
    assert rev.status_code == 201, rev.text
    r = rev.json()
    assert r["source_type"] == "REVERSAL" and r["reverses_entry_id"] == original["entry_id"]
    assert [(l["account_code"], l["debit"], l["credit"]) for l in r["lines"]] == [("1001", "0.00", "5000.00"), ("4001", "5000.00", "0.00")]
    assert client.get("/ledger/accounts/1001/balance", headers=auth_headers("ACCOUNTANT")).json()["balance"] == before  # back to where it was
    assert client.get(f"/ledger/entries/{original['entry_id']}", headers=auth_headers("ACCOUNTANT")).json()["status"] == "POSTED"  # the original is still there


def test_an_entry_cannot_be_reversed_twice_and_a_reversal_cannot_be_reversed(client, auth_headers):
    original = client.post("/ledger/entries", json=entry_body(GOOD), headers=auth_headers("ACCOUNTANT")).json()
    rev = client.post(f"/ledger/entries/{original['entry_id']}/reverse", json={"reason": "Wrong account"}, headers=auth_headers("ACCOUNTANT")).json()
    assert client.post(f"/ledger/entries/{original['entry_id']}/reverse", json={"reason": "Again"}, headers=auth_headers("ACCOUNTANT")).status_code == 409
    assert client.post(f"/ledger/entries/{rev['entry_id']}/reverse", json={"reason": "Undo the undo"}, headers=auth_headers("ACCOUNTANT")).status_code == 409
    assert client.post("/ledger/entries/JE-999999/reverse", json={"reason": "No such entry"}, headers=auth_headers("ACCOUNTANT")).status_code == 404
    assert client.post(f"/ledger/entries/{original['entry_id']}/reverse", json={"reason": "x"}, headers=auth_headers("ACCOUNTANT")).status_code == 422  # reason too short


# ---------------------------------------------------------------- balances
def test_account_balance_on_a_date(client, auth_headers):
    b = client.get("/ledger/accounts/1100/balance", params={"as_of": "2026-09-30"}, headers=auth_headers("ACCOUNTANT")).json()
    assert D(b["balance"]) == D("139394278.00") and b["normal_balance"] == "DEBIT"
    assert D(b["balance"]) == D(b["debit_total"]) - D(b["credit_total"])
    assert D(client.get("/ledger/accounts/1001/balance", params={"as_of": "2025-04-01"}, headers=auth_headers("ACCOUNTANT")).json()["balance"]) == D("19798436.00")


def test_a_credit_account_grows_with_credits(client, auth_headers):
    b = client.get("/ledger/accounts/2100/balance", params={"as_of": "2025-04-30"}, headers=auth_headers("ACCOUNTANT")).json()
    assert b["normal_balance"] == "CREDIT" and D(b["balance"]) == D(b["credit_total"]) - D(b["debit_total"])


def test_group_account_adds_up_its_sub_accounts(client, auth_headers):
    assets = client.get("/ledger/accounts/1000/balance", headers=auth_headers("ACCOUNTANT")).json()
    assert assets["is_group"] is True and D(assets["balance"]) == D("463762958.65")
    assert D(assets["balance"]) == D(client.get("/ledger/trial-balance", headers=auth_headers("ACCOUNTANT")).json()["assets"])


def test_unknown_account_is_404(client, auth_headers):
    assert client.get("/ledger/accounts/9999/balance", headers=auth_headers("ACCOUNTANT")).status_code == 404


def test_trial_balance_balances_and_the_accounting_equation_holds_every_month_end(db):
    for year, month in [(2025, m) for m in range(4, 13)] + [(2026, m) for m in range(1, 10)]:
        tb = ledger.trial_balance(db, date(year, month, calendar.monthrange(year, month)[1]))
        assert tb["balanced"] and tb["total_debit"] == tb["total_credit"], (year, month)
        assert tb["equation_holds"], (year, month)  # assets = liabilities + equity + income - expenses


def test_every_posted_entry_balances_and_its_totals_match_its_lines(db):
    rows = db.execute(text(
        "SELECT e.entry_id, e.total_debit, e.total_credit, SUM(l.debit), SUM(l.credit) FROM journal_entries e "
        "JOIN journal_lines l ON l.entry_id = e.entry_id GROUP BY e.entry_id, e.total_debit, e.total_credit")).all()
    assert len(rows) == 2524
    assert [r[0] for r in rows if round(r[3] - r[4], 2) != 0 or round(r[1] - r[3], 2) != 0 or round(r[2] - r[4], 2) != 0] == []


# ---------------------------------------------------------------- the API
def test_ledger_is_for_the_finance_team_only(client, auth_headers):
    assert client.get("/ledger/accounts").status_code == 401
    assert client.get("/ledger/accounts", headers=auth_headers("HR")).status_code == 403
    assert client.get("/ledger/accounts", headers=auth_headers("EMPLOYEE", "EMP-0002")).status_code == 403
    assert client.get("/ledger/accounts", headers=auth_headers("ACCOUNTANT")).status_code == 200 and client.get("/ledger/accounts", headers=auth_headers("ADMIN")).status_code == 200


def test_chart_of_accounts_and_entry_listing(client, auth_headers):
    accounts = client.get("/ledger/accounts", headers=auth_headers("ACCOUNTANT")).json()
    assert len(accounts) == 47 and any(a["account_code"] == "1100" and a["parent_code"] == "1000" for a in accounts)  # codes like "1000.0" were cleaned
    page = client.get("/ledger/entries", params={"source_type": "PAYROLL_RUN"}, headers=auth_headers("ACCOUNTANT")).json()
    assert page["total"] == 18 and all(i["source_type"] == "PAYROLL_RUN" for i in page["items"])
    assert client.get("/ledger/entries", params={"page_size": 101}, headers=auth_headers("ACCOUNTANT")).status_code == 422
    assert client.get("/ledger/entries/JE-999999", headers=auth_headers("ACCOUNTANT")).status_code == 404


def test_database_rejects_duplicate_payroll_ledger_source(db):
    existing = db.scalar(
        select(JournalEntry).where(
            JournalEntry.source_type == "PAYROLL_RUN",
            JournalEntry.source_id == "PR-2025-04",
        )
    )
    assert existing is not None

    duplicate = JournalEntry(
        entry_id="JE-999998",
        entry_date=existing.entry_date,
        posting_period=existing.posting_period,
        financial_year=existing.financial_year,
        description="Duplicate source regression test",
        source_type="PAYROLL_RUN",
        source_id="PR-2025-04",
        status="POSTED",
        total_debit=Decimal("1.00"),
        total_credit=Decimal("1.00"),
    )

    db.add(duplicate)
    try:
        with pytest.raises(IntegrityError):
            db.flush()
    finally:
        db.rollback()


def test_database_rejects_duplicate_ledger_idempotency_key(db):
    common = {
        "entry_date": date(2026, 9, 30),
        "posting_period": "2026-09",
        "financial_year": "2026-27",
        "description": "Idempotency regression test",
        "source_type": "MANUAL",
        "status": "POSTED",
        "total_debit": Decimal("1.00"),
        "total_credit": Decimal("1.00"),
        "idempotency_key": "test:duplicate-idempotency-key",
    }

    first = JournalEntry(
        entry_id="JE-IDEMP-001",
        source_id="IDEMPOTENCY-TEST-1",
        **common,
    )
    db.add(first)
    db.flush()

    duplicate = JournalEntry(
        entry_id="JE-IDEMP-002",
        source_id="IDEMPOTENCY-TEST-2",
        **common,
    )
    db.add(duplicate)

    try:
        with pytest.raises(IntegrityError):
            db.flush()
    finally:
        db.rollback()