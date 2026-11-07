"""Tasks 9 and 10, reference data: the chart of accounts and the clients load correctly and make sense."""
import pytest
from sqlalchemy import func, select

from app.models import Account, Client

DEBIT_TYPES = {"ASSET", "EXPENSE"}
CREDIT_TYPES = {"LIABILITY", "EQUITY", "INCOME"}
CONTRA = {"1590"}  # Accumulated Depreciation is an ASSET that behaves like a credit (it reduces the asset)


@pytest.fixture
def accounts(db):
    return {a.account_code: a for a in db.scalars(select(Account))}


def test_counts_and_types(db, accounts):
    assert len(accounts) == 47
    roots = sorted(a.account_code for a in accounts.values() if a.parent_code is None)
    assert roots == ["1000", "2000", "3000", "4000", "5000"]  # one root per account type
    by_type = {t: sum(1 for a in accounts.values() if a.account_type == t) for t in ("ASSET", "LIABILITY", "EQUITY", "INCOME", "EXPENSE")}
    assert by_type == {"ASSET": 9, "LIABILITY": 9, "EQUITY": 3, "INCOME": 6, "EXPENSE": 20}


def test_account_codes_are_strings_without_decimal_suffix(accounts):
    assert all(isinstance(code, str) and code.isdigit() for code in accounts)
    assert accounts["1001"].parent_code == "1000"


def test_every_parent_exists_and_is_a_group_of_the_same_type(accounts):
    for a in accounts.values():
        if a.parent_code is not None:
            parent = accounts[a.parent_code]
            assert parent.is_group == "Y" and parent.account_type == a.account_type, a.account_code


def test_only_group_accounts_have_children(accounts):
    parents = {a.parent_code for a in accounts.values() if a.parent_code is not None}
    assert all(accounts[p].is_group == "Y" for p in parents)
    assert all(a.is_group == "N" for code, a in accounts.items() if code not in parents)  # leaves can take postings


def test_normal_balance_follows_the_account_type(accounts):
    for a in accounts.values():
        expected = "DEBIT" if a.account_type in DEBIT_TYPES else "CREDIT"
        if a.account_code in CONTRA:
            expected = "CREDIT" if expected == "DEBIT" else "DEBIT"
        assert a.normal_balance == expected, f"{a.account_code} {a.account_name}"


def test_statement_follows_the_account_type(accounts):
    for a in accounts.values():
        assert a.statement == ("Profit & Loss" if a.account_type in ("INCOME", "EXPENSE") else "Balance Sheet")


def test_the_accounts_the_later_tasks_post_to_exist_and_can_take_postings(accounts):
    wanted = {
        "1001": "ASSET", "1100": "ASSET",  # bank, receivable (invoices and payments)
        "2100": "LIABILITY", "2110": "LIABILITY", "2120": "LIABILITY", "2130": "LIABILITY", "2140": "LIABILITY", "2200": "LIABILITY",
        "5001": "EXPENSE", "5002": "EXPENSE", "5003": "EXPENSE", "5004": "EXPENSE", "5005": "EXPENSE",  # payroll employer cost
        "4001": "INCOME", "4002": "INCOME", "4003": "INCOME", "4004": "INCOME",
    }
    for code, kind in wanted.items():
        assert accounts[code].account_type == kind and accounts[code].is_group == "N" and accounts[code].is_active == "Y", code


def test_clients_loaded(db):
    assert db.scalar(select(func.count()).select_from(Client)) == 28
    kinds = dict(db.execute(select(Client.client_type, func.count()).group_by(Client.client_type)).all())
    assert kinds == {"DOMESTIC": 17, "EXPORT": 11}


def test_every_client_books_to_a_real_income_account(db, accounts):
    for c in db.scalars(select(Client)):
        assert accounts[c.primary_service_line].account_type == "INCOME" and accounts[c.primary_service_line].is_group == "N", c.client_id


def test_domestic_clients_have_a_gst_number_and_export_clients_do_not(db):
    for c in db.scalars(select(Client)):
        if c.client_type == "DOMESTIC":
            assert c.country == "IN" and c.gst_registration, c.client_id
        else:
            assert c.country != "IN" and c.gst_registration is None, c.client_id


def test_payment_terms_and_behaviour_are_in_the_expected_sets(db):
    for c in db.scalars(select(Client)):
        assert c.payment_terms_days in (30, 45, 60) and c.payment_behaviour in ("prompt", "normal", "slow", "risky")
