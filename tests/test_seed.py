"""Task 3: the loader fills the tables, can be re-run, and never leaves a half-loaded database."""
import shutil
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import func, select

from app.config import settings
from app.models import Employee
from scripts import seed
from tests.conftest import TMP


def counts(db):
    return {name: db.scalar(select(func.count()).select_from(model)) for model, name in seed.LOAD_ORDER}


def test_counts_match_the_csv_files(db):
    c = counts(db)
    assert (c["departments"], c["roles"], c["employees"]) == (11, 58, 745)
    for _, name in seed.available_tables(Path(settings.data_dir)):  # tables whose CSV is in data/
        assert c[name] == len(pd.read_csv(f"{settings.data_dir}/{name}.csv"))


def test_running_the_loader_twice_changes_nothing(db):
    before = counts(db)
    seed.run(verbose=False)
    seed.run(verbose=False)
    db.expire_all()
    assert counts(db) == before


def test_a_failed_load_leaves_the_old_data_untouched(db):
    before = counts(db)
    bad = TMP / "bad_data"
    shutil.copytree(settings.data_dir, bad, dirs_exist_ok=True)
    roles = pd.read_csv(bad / "roles.csv", dtype=str)
    roles.loc[0, "department_id"] = "D99"  # a department that does not exist -> foreign key error mid-load
    roles.to_csv(bad / "roles.csv", index=False)
    with pytest.raises(Exception):
        seed.run(data_dir=bad, verbose=False)
    db.expire_all()
    assert counts(db) == before  # rolled back: still the full, original company


def test_manager_links_survive_the_two_step_employee_load(db):
    emp = db.get(Employee, "EMP-0001")
    assert emp.manager_id == "EMP-0002"  # EMP-0002 comes AFTER EMP-0001 in the file
    assert db.scalar(select(func.count()).select_from(Employee).where(Employee.manager_id.is_(None))) == 1


def test_integrity_checks_pass(db):
    results = seed.integrity_checks(db)
    assert results and all(ok for _, ok, _ in results)


def test_optional_files_that_are_missing_are_skipped_with_their_children(tmp_path):
    for f in Path(settings.data_dir).glob("*.csv"):
        if f.name not in ("invoices.csv", "journal_entries.csv"):
            shutil.copy(f, tmp_path / f.name)
    names = [n for _, n in seed.available_tables(tmp_path)]
    assert "invoices" not in names and "invoice_items" not in names and "invoice_payments" not in names  # parent missing -> children skipped
    assert "journal_entries" not in names and "journal_lines" not in names
    assert "chart_of_accounts" in names and "clients" in names


def test_a_missing_required_file_is_an_error(tmp_path):
    for f in Path(settings.data_dir).glob("*.csv"):
        if f.name != "departments.csv":
            shutil.copy(f, tmp_path / f.name)
    with pytest.raises(FileNotFoundError):
        seed.available_tables(tmp_path)
from app.models import Expense, Vendor


def test_vendor_and_expense_counts_match_csv_files(db):
    vendor_csv = pd.read_csv(Path(settings.data_dir) / "vendors.csv", dtype=str)
    expense_csv = pd.read_csv(Path(settings.data_dir) / "expenses.csv", dtype=str)

    assert db.scalar(select(func.count()).select_from(Vendor)) == len(vendor_csv)
    assert db.scalar(select(func.count()).select_from(Expense)) == len(expense_csv)


def test_expense_ledger_references_are_preserved(db):
    expense_csv = pd.read_csv(Path(settings.data_dir) / "expenses.csv", dtype=str)

    expense = expense_csv.loc[expense_csv["ledger_entry_id"].ne("")].iloc[0]
    loaded = db.get(Expense, expense["expense_id"])

    assert loaded is not None
    assert loaded.ledger_entry_id == expense["ledger_entry_id"]
    assert loaded.payment_ledger_entry_id == expense["payment_ledger_entry_id"]
