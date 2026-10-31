"""Task 9: the double-entry ledger. It must refuse anything unbalanced and never edit what is posted."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.errors import BusinessRuleError
from app.models import ChartAccount, JournalEntry, JournalLine
from app.services.ledger import (
    LineIn, account_balance, create_journal_entry, financial_year_of, money, posting_period_of,
    reverse_journal_entry, trial_balance,
)


pytestmark = pytest.mark.usefixtures("blank_books")  # these tests start from blank books

BANK, RECEIVABLE, PAYABLE, SALARY_EXP, CAPITAL, SALARY_PAYABLE, REVENUE = 1001, 1100, 2001, 5001, 3001, 2100, 4001
D = Decimal


def post(db, lines, day=date(2026, 4, 1), **over):
    args = dict(description="test", source_type="MANUAL", source_id="MJ-0001", created_by="U-0001")
    args.update(over)
    return create_journal_entry(db, lines, day, **args)


def two(amount, debit_acc=BANK, credit_acc=CAPITAL):
    return [LineIn(debit_acc, debit=amount), LineIn(credit_acc, credit=amount)]


def count(db, model):
    return db.scalar(select(func.count()).select_from(model))


# ------------------------------------------------------------------ the golden rule
def test_a_balanced_entry_is_posted(db):
    e = post(db, two("1000.00"))
    assert e.entry_id == "JE-000001" and e.status == "POSTED" and e.total_debit == e.total_credit == D("1000.00")
    assert [l.line_no for l in _lines(db, e)] == [1, 2]


def _lines(db, e):
    return list(db.scalars(select(JournalLine).where(JournalLine.entry_id == e.entry_id).order_by(JournalLine.line_no)))


def test_unbalanced_entry_is_refused_with_a_clear_message_and_saves_nothing(db):
    with pytest.raises(BusinessRuleError) as err:
        post(db, [LineIn(BANK, debit="1000"), LineIn(CAPITAL, credit="900")])
    assert err.value.status_code == 422
    assert "does not balance" in err.value.message and "1,000.00" in err.value.message and "900.00" in err.value.message
    assert "difference 100.00" in err.value.message
    assert count(db, JournalEntry) == 0 and count(db, JournalLine) == 0


def test_a_balanced_entry_can_have_many_lines(db):
    e = post(db, [LineIn(SALARY_EXP, debit="700"), LineIn(5004, debit="300"), LineIn(SALARY_PAYABLE, credit="400"), LineIn(2110, credit="600")])
    assert e.total_debit == D("1000.00") and count(db, JournalLine) == 4


@pytest.mark.parametrize(
    "lines, fragment",
    [
        ([LineIn(BANK, debit="100")], "at least two lines"),
        ([], "at least two lines"),
        ([LineIn(BANK, debit="100", credit="100"), LineIn(CAPITAL, credit="0")], "not both"),
        ([LineIn(BANK), LineIn(CAPITAL, credit="0")], "needs a debit or a credit"),
        ([LineIn(BANK, debit="-100"), LineIn(CAPITAL, credit="-100")], "cannot be negative"),
        ([LineIn(BANK, debit="100.005"), LineIn(CAPITAL, credit="100.005")], "more than 2 decimal places"),
        ([LineIn(BANK, debit="abc"), LineIn(CAPITAL, credit="1")], "not a number"),
        ([LineIn(BANK, debit="NaN"), LineIn(CAPITAL, credit="1")], "not a finite number"),
        ([LineIn(9999, debit="5"), LineIn(CAPITAL, credit="5")], "does not exist"),
        ([LineIn(1000, debit="5"), LineIn(CAPITAL, credit="5")], "is a heading"),  # 1000 = Assets (group)
        ([LineIn(BANK, debit="5", cost_center_department_id="D99"), LineIn(CAPITAL, credit="5")], "Unknown cost centre"),
    ],
)
def test_bad_lines_are_refused(db, lines, fragment):
    with pytest.raises(BusinessRuleError) as err:
        post(db, lines)
    assert fragment in err.value.message
    assert count(db, JournalEntry) == 0


def test_inactive_account_is_refused(db):
    db.get(ChartAccount, 5112).is_active = "N"
    db.flush()
    with pytest.raises(BusinessRuleError, match="not active"):
        post(db, two("5", debit_acc=5112))


@pytest.mark.parametrize("field, value", [("source_type", "GIFT"), ("description", "  "), ("created_by", "")])
def test_bad_header_fields_are_refused(db, field, value):
    with pytest.raises(BusinessRuleError):
        post(db, two("5"), **{field: value})


def test_money_is_exact_decimal():
    assert money("0.10", "x") + money("0.20", "x") == D("0.30")  # the float trap: 0.1 + 0.2 != 0.3 in floats
    assert money(5, "x") == D("5.00")


def test_float_noise_cannot_unbalance_an_entry(db):
    e = post(db, [LineIn(BANK, debit=D("0.1")), LineIn(BANK, debit=D("0.2")), LineIn(CAPITAL, credit=D("0.3"))])
    assert e.total_debit == D("0.30")


# ------------------------------------------------------------------ dates and numbering
@pytest.mark.parametrize(
    "day, period, year",
    [(date(2026, 3, 31), "2026-03", "2025-26"), (date(2026, 4, 1), "2026-04", "2026-27"), (date(2025, 12, 25), "2025-12", "2025-26"), (date(2025, 4, 1), "2025-04", "2025-26")],
)
def test_posting_period_and_financial_year(day, period, year):
    assert posting_period_of(day) == period and financial_year_of(day) == year


def test_ids_count_up_and_the_entry_keeps_its_period(db):
    a = post(db, two("1"), date(2026, 3, 31))
    b = post(db, two("2"), date(2026, 4, 1))
    assert (a.entry_id, b.entry_id) == ("JE-000001", "JE-000002")
    assert (a.posting_period, a.financial_year, b.posting_period, b.financial_year) == ("2026-03", "2025-26", "2026-04", "2026-27")
    assert [l.line_id for l in _lines(db, b)] == ["JL-000003", "JL-000004"]


# ------------------------------------------------------------------ balances
def test_balance_grows_on_the_normal_side(db):
    post(db, [LineIn(BANK, debit="5000"), LineIn(CAPITAL, credit="5000")])
    post(db, [LineIn(SALARY_EXP, debit="800"), LineIn(BANK, credit="800")])
    assert account_balance(db, BANK)["balance"] == D("4200.00")  # asset: debit minus credit
    assert account_balance(db, CAPITAL)["balance"] == D("5000.00")  # equity: credit minus debit
    assert account_balance(db, SALARY_EXP)["balance"] == D("800.00")  # expense: debit side


def test_contra_account_grows_on_its_credit_side(db):
    post(db, [LineIn(5201, debit="100"), LineIn(1590, credit="100")])  # depreciation: debit expense, credit accumulated depreciation
    assert account_balance(db, 1590)["balance"] == D("100.00")


def test_balance_on_a_date_ignores_later_entries(db):
    post(db, two("1000"), date(2026, 4, 1))
    post(db, two("500"), date(2026, 5, 1))
    assert account_balance(db, BANK, date(2026, 4, 30))["balance"] == D("1000.00")
    assert account_balance(db, BANK, date(2026, 5, 1))["balance"] == D("1500.00")  # the date itself counts
    assert account_balance(db, BANK, date(2026, 3, 31))["balance"] == D("0.00")
    assert account_balance(db, BANK)["balance"] == D("1500.00")


def test_group_account_adds_up_its_children(db):
    post(db, [LineIn(BANK, debit="300"), LineIn(CAPITAL, credit="300")])
    post(db, [LineIn(RECEIVABLE, debit="200"), LineIn(REVENUE, credit="200")])
    assert account_balance(db, 1000)["balance"] == D("500.00")  # all assets
    assert account_balance(db, 4000)["balance"] == D("200.00")  # all income


def test_unknown_account_balance_is_404(db):
    with pytest.raises(BusinessRuleError) as err:
        account_balance(db, 9999)
    assert err.value.status_code == 404


def test_trial_balance_balances_and_the_accounting_equation_holds(db):
    post(db, [LineIn(BANK, debit="10000"), LineIn(CAPITAL, credit="10000")])
    post(db, [LineIn(RECEIVABLE, debit="1180"), LineIn(REVENUE, credit="1000"), LineIn(2200, credit="180")])
    post(db, [LineIn(SALARY_EXP, debit="400"), LineIn(BANK, credit="400")])
    tb = trial_balance(db)
    assert tb["balanced"] and tb["total_debit"] == tb["total_credit"] == D("11180.00")  # net balances: bank 10000-400, receivable 1180, expense 400
    eq = tb["equation"]
    assert eq["holds"] and eq["assets"] == D("10780.00")
    assert eq["liabilities"] + eq["equity"] + eq["income"] - eq["expenses"] == D("10780.00")


# ------------------------------------------------------------------ posted entries are read-only
def test_a_posted_entry_cannot_be_edited(db):
    e = post(db, two("1000"))
    db.commit()
    e.description = "quietly changed"
    with pytest.raises(BusinessRuleError, match="cannot be edited or deleted") as err:
        db.flush()
    assert err.value.status_code == 409
    db.rollback()
    assert db.get(JournalEntry, e.entry_id).description == "test"


def test_a_posted_line_cannot_be_edited_or_deleted(db):
    e = post(db, two("1000"))
    db.commit()
    line = _lines(db, e)[0]
    line.debit = D("1")
    with pytest.raises(BusinessRuleError):
        db.flush()
    db.rollback()
    line = _lines(db, e)[0]
    db.delete(line)
    with pytest.raises(BusinessRuleError):
        db.flush()
    db.rollback()
    assert count(db, JournalLine) == 2


def test_the_database_itself_refuses_a_line_that_is_both_debit_and_credit(db):
    from sqlalchemy import insert
    from sqlalchemy.exc import IntegrityError

    e = post(db, two("10"))
    with pytest.raises(IntegrityError):
        db.execute(insert(JournalLine).values(line_id="JL-999999", entry_id=e.entry_id, line_no=9, account_code=BANK, debit=5, credit=5))
    db.rollback()


# ------------------------------------------------------------------ reversal
def test_reversal_mirrors_the_entry_and_nets_to_zero(db):
    original = post(db, [LineIn(SALARY_EXP, debit="800", cost_center_department_id="D01"), LineIn(BANK, credit="800")], date(2026, 4, 1))
    rev = reverse_journal_entry(db, original.entry_id, "U-0002", "wrong amount", date(2026, 4, 2))
    assert rev.source_type == "MANUAL" and rev.source_id == f"REV-{original.entry_id}"
    assert rev.reversal_of_source_id == original.source_id and "wrong amount" in rev.description
    mirrored = [(l.account_code, l.debit, l.credit, l.cost_center_department_id) for l in _lines(db, rev)]
    assert mirrored == [(SALARY_EXP, D("0"), D("800"), "D01"), (BANK, D("800"), D("0"), None)]
    assert account_balance(db, SALARY_EXP)["balance"] == 0 and account_balance(db, BANK)["balance"] == 0
    assert account_balance(db, SALARY_EXP, date(2026, 4, 1))["balance"] == D("800.00")  # history still shows it
    assert count(db, JournalEntry) == 2  # the original is still there


def test_an_entry_can_only_be_reversed_once_and_a_reversal_cannot_be_reversed(db):
    original = post(db, two("50"))
    rev = reverse_journal_entry(db, original.entry_id, "U-0002", "oops", date(2026, 4, 2))
    with pytest.raises(BusinessRuleError, match="already reversed") as err:
        reverse_journal_entry(db, original.entry_id, "U-0002", "again", date(2026, 4, 3))
    assert err.value.status_code == 409
    with pytest.raises(BusinessRuleError, match="cannot itself be reversed"):
        reverse_journal_entry(db, rev.entry_id, "U-0002", "undo the undo", date(2026, 4, 3))


def test_reversal_rules(db):
    original = post(db, two("50"), date(2026, 4, 10))
    with pytest.raises(BusinessRuleError, match="before the entry"):
        reverse_journal_entry(db, original.entry_id, "U-0002", "x", date(2026, 4, 9))
    with pytest.raises(BusinessRuleError, match="needs a reason"):
        reverse_journal_entry(db, original.entry_id, "U-0002", " ", date(2026, 4, 11))
    with pytest.raises(BusinessRuleError) as err:
        reverse_journal_entry(db, "JE-999999", "U-0002", "x")
    assert err.value.status_code == 404


# ------------------------------------------------------------------ the API
def manual(client, amount="1000.00", **over):
    body = {
        "entry_date": "2026-04-01", "description": "Owner puts money in", "created_by": "U-0099",
        "lines": [{"account_code": BANK, "debit": amount}, {"account_code": CAPITAL, "credit": amount}], **over,
    }
    return client.post("/journal-entries", json=body)


def test_api_posts_a_manual_entry_and_reads_it_back(client):
    r = manual(client)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["entry_id"] == "JE-000001" and body["source_type"] == "MANUAL" and body["source_id"] == "MJ-0001"
    assert body["status"] == "POSTED" and Decimal(body["total_debit"]) == Decimal(body["total_credit"]) == 1000
    assert [l["line_no"] for l in body["lines"]] == [1, 2]
    assert client.get("/journal-entries/JE-000001").json() == body
    assert manual(client).json()["source_id"] == "MJ-0002"


def test_api_refuses_an_unbalanced_entry_and_saves_nothing(client):
    bad = {"entry_date": "2026-04-01", "description": "x", "created_by": "U-0099", "lines": [{"account_code": BANK, "debit": "1000"}, {"account_code": CAPITAL, "credit": "900"}]}
    r = client.post("/journal-entries", json=bad)
    assert r.status_code == 422 and "does not balance" in r.json()["detail"] and "difference 100.00" in r.json()["detail"]
    assert client.get("/journal-entries").json()["total"] == 0


@pytest.mark.parametrize("change", [{"lines": []}, {"description": ""}, {"entry_date": "soon"}, {"unknown": 1}, {"created_by": ""}])
def test_api_bad_input_is_422(client, change):
    assert manual(client, **change).status_code == 422


def test_api_has_no_edit_and_no_delete_for_entries(client):
    manual(client)
    assert client.put("/journal-entries/JE-000001", json={}).status_code == 405
    assert client.patch("/journal-entries/JE-000001", json={}).status_code == 405
    assert client.delete("/journal-entries/JE-000001").status_code == 405


def test_api_reverse_and_balances(client):
    manual(client, "2500.00")
    assert Decimal(client.get(f"/accounts/{BANK}/balance").json()["balance"]) == 2500
    r = client.post("/journal-entries/JE-000001/reverse", json={"created_by": "U-0099", "reason": "entered twice", "entry_date": "2026-04-02"})
    assert r.status_code == 201 and r.json()["reversal_of_source_id"] == "MJ-0001"
    assert Decimal(client.get(f"/accounts/{BANK}/balance").json()["balance"]) == 0
    assert Decimal(client.get(f"/accounts/{BANK}/balance", params={"on": "2026-04-01"}).json()["balance"]) == 2500
    assert client.post("/journal-entries/JE-000001/reverse", json={"created_by": "U-0099", "reason": "again"}).status_code == 409
    assert client.post("/journal-entries/JE-999999/reverse", json={"created_by": "U-0099", "reason": "x"}).status_code == 404


def test_api_reading(client):
    manual(client)
    assert client.get("/journal-entries/JE-999999").status_code == 404
    assert client.get("/accounts/9999/balance").status_code == 404
    assert client.get("/accounts/1001/balance", params={"on": "tomorrow"}).status_code == 422
    assert client.get("/journal-entries", params={"account_code": BANK}).json()["total"] == 1
    assert client.get("/journal-entries", params={"account_code": SALARY_EXP}).json()["total"] == 0
    assert client.get("/journal-entries", params={"posting_period": "2026-04"}).json()["total"] == 1
    assert client.get("/journal-entries", params={"source_type": "invoice"}).json()["total"] == 0
    tb = client.get("/ledger/trial-balance").json()
    assert tb["balanced"] and tb["equation"]["holds"] and len(tb["rows"]) == 2


def test_api_chart_of_accounts(client):
    accounts = client.get("/accounts").json()
    assert len(accounts) == 47 and accounts[0]["account_code"] == 1000
    assert len(client.get("/accounts", params={"postable_only": True}).json()) == 47 - 5
    assert {a["account_type"] for a in client.get("/accounts", params={"account_type": "income"}).json()} == {"INCOME"}


# ------------------------------------------------------------------ the evidence scripts
def test_show_entry_prints_a_balanced_table(db):
    from scripts.show_entry import render

    e = post(db, [LineIn(SALARY_EXP, debit="40000.50", cost_center_department_id="D01"), LineIn(SALARY_PAYABLE, credit="40000.50")])
    db.commit()
    text = render(e.entry_id)
    assert "5001 Salaries & Wages" in text and "40,000.50" in text and "Balanced: yes" in text
    assert render("JE-999999") == "JE-999999 not found"


def test_export_writes_the_same_headers_and_rows(db, tmp_path):
    from scripts.export_tables import export

    post(db, two("10"))
    db.commit()
    counts = export(tmp_path, ["chart_of_accounts", "journal_entries", "journal_lines"])
    assert counts == {"chart_of_accounts": 47, "journal_entries": 1, "journal_lines": 2}
    header = (tmp_path / "journal_lines.csv").read_text().splitlines()[0]
    assert header == "line_id,entry_id,line_no,account_code,debit,credit,cost_center_department_id,line_description"
