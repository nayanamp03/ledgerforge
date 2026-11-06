"""Task 2: the migrations alone must build every table, with the right keys and indexes."""
from alembic import command
from sqlalchemy import create_engine, inspect

from tests.conftest import TMP, alembic_config

# EXPECTED = {
#     "departments", "roles", "employees", "employee_assignments",
#     "salary_components", "salary_revisions", "salary_structures", "alembic_version",
# }

EXPECTED = {
    "departments", "roles", "employees", "employee_assignments",
    "salary_components", "salary_revisions", "salary_structures",
    "leave_types", "holidays", "attendance", "leave_requests", "leave_balances",
    "statutory_rates", "tax_slabs", "tax_parameters", "payroll_runs",
    "payroll_items", "payroll_adjustments",
    "chart_of_accounts", "journal_entries", "journal_lines",
    "clients", "invoices", "invoice_items", "invoice_payments",
    "alembic_version", "vendors", "expenses", "users", "tax_rule_audit",
}

def test_migrations_build_all_tables_on_an_empty_database():
    url = f"sqlite:///{TMP / 'empty.db'}"
    command.upgrade(alembic_config(url), "head")
    insp = inspect(create_engine(url))
    assert set(insp.get_table_names()) == EXPECTED


def test_foreign_keys_and_indexes():
    url = f"sqlite:///{TMP / 'empty2.db'}"
    command.upgrade(alembic_config(url), "head")
    insp = inspect(create_engine(url))
    fks = {(fk["constrained_columns"][0], fk["referred_table"]) for fk in insp.get_foreign_keys("employees")}
    assert ("manager_id", "employees") in fks  # a manager is another employee
    assert ("department_id", "departments") in fks and ("role_id", "roles") in fks
    indexed = {tuple(ix["column_names"]) for ix in insp.get_indexes("employees")}
    assert ("manager_id",) in indexed and ("department_id",) in indexed


def test_downgrade_removes_everything():
    url = f"sqlite:///{TMP / 'empty3.db'}"
    command.upgrade(alembic_config(url), "head")
    command.downgrade(alembic_config(url), "base")
    assert set(inspect(create_engine(url)).get_table_names()) == {"alembic_version"}
