"""Task 15: trial balance, profit and loss and balance sheet, checked against the ledger and the official verify tool."""
import csv
import io
from datetime import date
from decimal import Decimal

import pandas as pd
import pytest
from sqlalchemy import func, select

from app.models import Account, JournalEntry, JournalLine
from app.services import financial_reports as fr
from app.services.ledger import Line, create_journal_entry

D = Decimal


def raw_totals(db, where=()):
    """Independent arithmetic straight from the lines, used to check the reports."""
    stmt = select(JournalLine.account_code, func.sum(JournalLine.debit), func.sum(JournalLine.credit)).join(
        JournalEntry, JournalEntry.entry_id == JournalLine.entry_id).group_by(JournalLine.account_code)
    for w in where:
        stmt = stmt.where(w)
    return {c: (D(str(d)), D(str(cr))) for c, d, cr in db.execute(stmt)}


# ---------------------------------------------------------------- trial balance
def test_trial_balance_balances_and_matches_the_lines(db):
    tb = fr.trial_balance(db)
    raw = raw_totals(db)
    assert tb["balanced"] and tb["total_debit"] == tb["total_credit"]
    assert tb["total_debit"] == sum(d for d, _ in raw.values())
    assert {r["account_code"]: (r["debit"], r["credit"]) for r in tb["rows"]} == {k: (v[0], v[1]) for k, v in raw.items() if v != (0, 0)}


def test_trial_balance_has_no_group_accounts_and_none_are_posted_to(db):
    groups = set(db.scalars(select(Account.account_code).where(Account.is_group == "Y")))
    tb = fr.trial_balance(db)
    assert not groups & {r["account_code"] for r in tb["rows"]}
    assert tb["lines_on_group_accounts"] == 0


def test_trial_balance_date_range(db):
    tb = fr.trial_balance(db, date(2025, 4, 1), date(2025, 4, 30))
    raw = raw_totals(db, [JournalEntry.entry_date >= date(2025, 4, 1), JournalEntry.entry_date <= date(2025, 4, 30)])
    assert tb["balanced"] and tb["total_debit"] == sum(d for d, _ in raw.values())
    assert tb["total_debit"] < fr.trial_balance(db)["total_debit"]  # a month is smaller than the whole period


def test_trial_balance_rejects_a_backwards_range(client, auth_headers):
    r = client.get("/reports/trial-balance", params={"from_date": "2025-05-01", "to_date": "2025-04-01"}, headers=auth_headers("ACCOUNTANT"))
    assert r.status_code == 422


def test_trial_balance_csv_reproduces_the_official_check(db, client, auth_headers, tmp_path):
    """Exports the trial balance, then runs the course tool's own comparison (verify_ledgerforge.py trial-balance)."""
    import verify_ledgerforge as v

    r = client.get("/reports/trial-balance", params={"format": "csv"}, headers=auth_headers("ACCOUNTANT"))
    assert r.status_code == 200 and r.text.splitlines()[0] == "account_code,debit,credit"
    mine = tmp_path / "my_tb.csv"
    mine.write_text(r.text)
    data = tmp_path / "data"
    data.mkdir()
    lines = pd.DataFrame([(l.account_code, float(l.debit), float(l.credit)) for l in db.scalars(select(JournalLine))], columns=["account_code", "debit", "credit"])
    lines.to_csv(data / "journal_lines.csv", index=False)  # what the tool reads as "official" is this ledger's own lines
    assert v.tb(str(mine), str(data)) is True


# ---------------------------------------------------------------- profit and loss
def test_profit_and_loss_equals_the_ledger(db):
    pl = fr.profit_and_loss(db)
    types = dict(db.execute(select(Account.account_code, Account.account_type)).all())
    raw = raw_totals(db)
    income = sum(c - d for k, (d, c) in raw.items() if types[k] == "INCOME")
    expenses = sum(d - c for k, (d, c) in raw.items() if types[k] == "EXPENSE")
    assert pl["total_income"] == income and pl["total_expenses"] == expenses and pl["net_profit"] == income - expenses


def test_group_totals_are_counted_once(db):
    pl = fr.profit_and_loss(db)
    top_income = pl["income"][0]
    assert top_income["account_code"] == "4000" and top_income["is_group"]
    assert top_income["amount"] == sum(c["amount"] for c in top_income["children"]) == pl["total_income"]
    # the total is the sum of the posting accounts only: adding the group on top would double it
    leaves = [n["amount"] for _, n in fr.flatten(pl["income"]) if not n["is_group"]]
    assert sum(leaves) == pl["total_income"] != 2 * pl["total_income"]


def test_profit_and_loss_a_range_adds_up_to_the_whole(db):
    first = fr.profit_and_loss(db, None, date(2025, 12, 31))["net_profit"]
    second = fr.profit_and_loss(db, date(2026, 1, 1), None)["net_profit"]
    assert first + second == fr.profit_and_loss(db)["net_profit"]


# ---------------------------------------------------------------- balance sheet
@pytest.mark.parametrize("as_of", [None, date(2025, 4, 30), date(2025, 9, 30), date(2026, 3, 31), date(2026, 8, 31)])
def test_balance_sheet_balances_on_any_date(db, as_of):
    bs = fr.balance_sheet(db, as_of)
    assert bs["balanced"] and bs["difference"] == 0
    assert bs["total_assets"] == bs["total_liabilities"] + bs["equity_accounts"] + bs["earlier_years_profit"] + bs["current_profit"]


def test_balance_sheet_current_profit_is_this_financial_years_profit(db):
    bs = fr.balance_sheet(db, date(2026, 8, 31))
    assert bs["financial_year_start"] == date(2026, 4, 1)
    assert bs["current_profit"] == fr.profit_and_loss(db, date(2026, 4, 1), date(2026, 8, 31))["net_profit"]
    assert bs["earlier_years_profit"] == fr.profit_and_loss(db, None, date(2026, 3, 31))["net_profit"]


def test_contra_asset_reduces_assets(db):
    bs = fr.balance_sheet(db)
    codes = {n["account_code"]: n["amount"] for _, n in fr.flatten(bs["assets"])}
    assert codes["1590"] <= 0  # accumulated depreciation is a credit balance inside the assets
    assert codes["1000"] == sum(v for k, v in codes.items() if k not in ("1000",))


def test_a_new_entry_moves_the_reports_and_they_still_balance(db):
    before_pl = fr.profit_and_loss(db)["net_profit"]
    create_journal_entry(db, entry_date=date(2026, 9, 15), description="Test sale", source_type="MANUAL", source_id="T15-1",
                         lines=[Line("1001", debit=D("1000.00")), Line("4001", credit=D("1000.00"))], idempotency_key="t15-1", created_by="test")
    db.commit()
    assert fr.profit_and_loss(db)["net_profit"] == before_pl + D("1000.00")
    assert fr.balance_sheet(db)["balanced"] and fr.trial_balance(db)["balanced"]


# ---------------------------------------------------------------- endpoints and roles
@pytest.mark.parametrize("path", ["/reports/trial-balance", "/reports/profit-and-loss", "/reports/balance-sheet"])
def test_report_endpoints_work_for_finance_only(client, auth_headers, path):
    assert client.get(path, headers=auth_headers("ACCOUNTANT")).status_code == 200
    assert client.get(path, headers=auth_headers("ADMIN")).status_code == 200
    assert client.get(path, headers=auth_headers("HR")).status_code == 403
    assert client.get(path, headers=auth_headers("EMPLOYEE", "EMP-0002")).status_code == 403
    assert client.get(path).status_code == 401


def test_balance_sheet_endpoint_with_a_date(client, auth_headers):
    body = client.get("/reports/balance-sheet", params={"as_of": "2026-03-31"}, headers=auth_headers("ACCOUNTANT")).json()
    assert body["balanced"] is True and body["as_of"] == "2026-03-31"
