"""Task 9, step 5: a payroll run is posted into the ledger from the ENGINE's figures, and the books agree with payroll."""
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.errors import BusinessRuleError
from app.models import JournalEntry, JournalLine, PayrollItem, PayrollRun
from app.services.ledger import account_balance, reverse_journal_entry, trial_balance
from app.services.payroll_posting import build_lines, calculate_with_departments, post_payroll_run, reconcile_payroll


pytestmark = pytest.mark.usefixtures("blank_books")  # these tests start from blank books

HR = {"X-Role": "HR"}
D = Decimal
EXPENSES = (5001, 5002, 5003, 5004, 5005)


def line_sums(db, entry_id):
    out = {}
    for code, debit, credit in db.execute(
        select(JournalLine.account_code, func.sum(JournalLine.debit), func.sum(JournalLine.credit)).where(JournalLine.entry_id == entry_id).group_by(JournalLine.account_code)
    ):
        out[code] = (D(debit), D(credit))
    return out


def official_totals(db, run_id, column):
    return D(db.scalar(select(func.coalesce(func.sum(getattr(PayrollItem, column)), 0)).where(PayrollItem.run_id == run_id)))


def test_a_run_is_posted_as_one_balanced_entry_dated_the_last_day_of_the_period(db):
    run = db.get(PayrollRun, "PR-2025-04")
    entry = post_payroll_run(db, "PR-2025-04", "U-0099")
    assert entry.source_type == "PAYROLL_RUN" and entry.source_id == "PR-2025-04" and entry.entry_date == run.period_end
    assert entry.posting_period == "2025-04" and entry.financial_year == "2025-26" and entry.total_debit == entry.total_credit
    assert run.journal_entry_id == entry.entry_id  # the run points at the entry that exists


def test_posted_amounts_equal_the_official_run_totals_to_the_paisa(db):
    run = db.get(PayrollRun, "PR-2025-04")
    entry = post_payroll_run(db, "PR-2025-04", "U-0099")
    s = line_sums(db, entry.entry_id)
    assert sum(s[a][0] for a in EXPENSES if a in s) == run.total_employer_cost  # employer cost
    assert s[2100][1] == run.total_net  # net pay owed to employees
    for account, columns in {5001: ["earned_fixed_pay"], 5002: ["overtime_pay"], 5003: ["variable_pay"], 5004: ["pf_employer"], 5005: ["esi_employer"]}.items():
        assert s[account][0] == sum(official_totals(db, "PR-2025-04", c) for c in columns), account
    assert s[2110][1] == official_totals(db, "PR-2025-04", "pf_employee") + official_totals(db, "PR-2025-04", "pf_employer")
    assert s[2120][1] == official_totals(db, "PR-2025-04", "esi_employee") + official_totals(db, "PR-2025-04", "esi_employer")
    assert s[2130][1] == official_totals(db, "PR-2025-04", "tds")
    assert s[2140][1] == official_totals(db, "PR-2025-04", "professional_tax")


def test_cost_is_charged_to_the_right_department(db):
    """The department split of each expense account matches the department_id in the official payroll items."""
    entry = post_payroll_run(db, "PR-2025-04", "U-0099")
    mine = {
        (l.cost_center_department_id, l.account_code): l.debit
        for l in db.scalars(select(JournalLine).where(JournalLine.entry_id == entry.entry_id, JournalLine.account_code.in_(EXPENSES)))
    }
    official = {}
    for dept, basic, overtime, bonus, pf, esi in db.execute(
        select(PayrollItem.department_id, func.sum(PayrollItem.earned_fixed_pay), func.sum(PayrollItem.overtime_pay), func.sum(PayrollItem.variable_pay), func.sum(PayrollItem.pf_employer), func.sum(PayrollItem.esi_employer))
        .where(PayrollItem.run_id == "PR-2025-04").group_by(PayrollItem.department_id)
    ):
        for account, amount in zip(EXPENSES, (basic, overtime, bonus, pf, esi)):
            if D(amount):
                official[(dept, account)] = D(amount)
    assert mine == official


def test_every_expense_line_has_a_cost_centre_and_every_liability_line_has_none(db):
    entry = post_payroll_run(db, "PR-2025-04", "U-0099")
    for l in db.scalars(select(JournalLine).where(JournalLine.entry_id == entry.entry_id)):
        assert (l.cost_center_department_id is not None) == (l.account_code in EXPENSES)


def test_a_run_cannot_be_posted_twice_and_a_reversal_frees_nothing(db):
    entry = post_payroll_run(db, "PR-2025-04", "U-0099")
    with pytest.raises(BusinessRuleError, match="already posted") as err:
        post_payroll_run(db, "PR-2025-04", "U-0099")
    assert err.value.status_code == 409
    reverse_journal_entry(db, entry.entry_id, "U-0099", "test")
    assert db.scalar(select(func.count()).select_from(JournalEntry)) == 2


def test_an_unknown_run_is_404(db):
    with pytest.raises(BusinessRuleError) as err:
        post_payroll_run(db, "PR-2099-01", "U-0099")
    assert err.value.status_code == 404


def test_posting_uses_the_engine_not_the_answer_key(db):
    """Delete the official payroll items: the engine still posts the same entry."""
    from sqlalchemy import delete

    first = line_sums(db, post_payroll_run(db, "PR-2025-04", "U-0099").entry_id)
    db.rollback()
    db.execute(delete(PayrollItem))
    again = line_sums(db, post_payroll_run(db, "PR-2025-04", "U-0099").entry_id)
    assert first == again
    db.rollback()


def test_the_books_after_posting_balance_and_show_the_liabilities(db):
    post_payroll_run(db, "PR-2025-04", "U-0099")
    tb = trial_balance(db)
    assert tb["balanced"] and tb["equation"]["holds"]
    run = db.get(PayrollRun, "PR-2025-04")
    assert account_balance(db, 2100)["balance"] == run.total_net  # owed to employees until they are paid
    assert account_balance(db, 5000)["balance"] == run.total_employer_cost  # the whole Expenses heading... of payroll only so far
    assert account_balance(db, 2100, run.period_start)["balance"] == 0  # nothing before the period end


def test_all_18_runs_post_and_reconcile_to_zero_difference(db):
    for run_id in db.scalars(select(PayrollRun.run_id).order_by(PayrollRun.period_start)).all():
        post_payroll_run(db, run_id, "U-0099")
    rec = reconcile_payroll(db)
    assert rec["posted"] == 18 and rec["not_posted"] == 0 and rec["all_match"] and rec["largest_difference"] == 0
    assert all(r["status"] == "OK" and r["cost_difference"] == 0 and r["net_difference"] == 0 for r in rec["runs"])
    assert trial_balance(db)["balanced"]


def test_reconciliation_notices_when_the_books_are_wrong(db):
    """Check 2 must catch a difference. Post a run, then book a stray extra salary cost against it."""
    from app.services.ledger import LineIn, create_journal_entry
    from datetime import date

    post_payroll_run(db, "PR-2025-04", "U-0099")
    assert reconcile_payroll(db)["all_match"]
    run = db.get(PayrollRun, "PR-2025-04")
    entry = db.get(JournalEntry, run.journal_entry_id)
    db.expunge(entry)  # pretend the run pointed to a different, wrong entry
    run.journal_entry_id = create_journal_entry(db, [LineIn(5001, debit="10", cost_center_department_id="D01"), LineIn(2100, credit="10")], date(2025, 4, 30), "wrong", "PAYROLL_RUN", "PR-2025-04", "U-0099").entry_id
    rec = reconcile_payroll(db)
    assert not rec["all_match"] and rec["runs"][0]["status"] == "DIFFERENT" and rec["largest_difference"] > 0


def test_unposted_runs_are_reported_as_not_posted(db):
    rec = reconcile_payroll(db)
    assert rec["posted"] == 0 and rec["not_posted"] == 18 and not rec["all_match"]
    assert {r["status"] for r in rec["runs"]} == {"NOT POSTED"}


def test_the_pending_payment_run_posts_too(db):
    entry = post_payroll_run(db, "PR-2026-09", "U-0099")
    run = db.get(PayrollRun, "PR-2026-09")
    assert run.status == "POSTED - PAYMENT PENDING" and entry.posting_period == "2026-09"
    assert reconcile_payroll(db)["runs"][-1]["status"] == "OK"


def test_the_department_is_the_one_on_the_last_day_worked_in_the_period_for_all_7340_official_rows(db):
    """Transfers mid-month charge the whole month to the new department; leavers keep their last department."""
    from app.models import PayrollItem

    official = {(i.run_id, i.employee_id): i.department_id for i in db.scalars(select(PayrollItem))}
    assert len(official) == 7340
    mine = {}
    for run in db.scalars(select(PayrollRun).order_by(PayrollRun.period_start)):
        results = calculate_with_departments(db, run)
        assert len(results) == run.employees_paid
        mine.update({(run.run_id, r.employee_id): dept for dept, r in results})
    assert mine == official


def test_a_mid_month_transfer_is_charged_to_the_new_department(db):
    """EMP-0194 moved from D03 to D02 on 4 Feb 2026: the whole of February's cost goes to D02."""
    run = db.get(PayrollRun, "PR-2026-02")
    assert {r.employee_id: dept for dept, r in calculate_with_departments(db, run)}["EMP-0194"] == "D02"


# ------------------------------------------------------------------ the API
def test_api_posts_a_run_for_hr_and_refuses_everyone_else(client):
    assert client.post("/payroll/runs/PR-2025-04/post", json={"created_by": "U-0099"}).status_code == 401  # nobody identified
    assert client.post("/payroll/runs/PR-2025-04/post", json={"created_by": "U-0099"}, headers={"X-Role": "EMPLOYEE", "X-Employee-Id": "EMP-0002"}).status_code == 403
    r = client.post("/payroll/runs/PR-2025-04/post", json={"created_by": "U-0099"}, headers=HR)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["source_type"] == "PAYROLL_RUN" and Decimal(body["total_debit"]) == Decimal(body["total_credit"]) and len(body["lines"]) > 6
    assert client.post("/payroll/runs/PR-2025-04/post", json={"created_by": "U-0099"}, headers=HR).status_code == 409
    assert client.post("/payroll/runs/PR-2099-01/post", json={"created_by": "U-0099"}, headers=HR).status_code == 404
    assert client.post("/payroll/runs/PR-2025-05/post", json={}, headers=HR).status_code == 422


def test_api_reconciliation(client):
    assert client.get("/payroll/ledger-reconciliation").status_code == 401
    assert client.get("/payroll/ledger-reconciliation", headers={"X-Role": "EMPLOYEE", "X-Employee-Id": "EMP-0002"}).status_code == 403
    client.post("/payroll/runs/PR-2025-04/post", json={"created_by": "U-0099"}, headers=HR)
    rec = client.get("/payroll/ledger-reconciliation", headers=HR).json()
    assert rec["posted"] == 1 and rec["not_posted"] == 17 and rec["runs"][0]["status"] == "OK"
