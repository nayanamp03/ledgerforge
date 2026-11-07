"""Task 9: payroll runs posted to the ledger from the payroll engine's figures."""
from decimal import Decimal

from sqlalchemy import delete, select

from app.models import JournalEntry, JournalLine, PayrollRun
from app.services.ledger import entry_lines
from app.services.payroll_posting import build_payroll_lines, compare_with_posted, post_payroll_run

D = Decimal


def test_engine_posting_equals_the_official_entry_for_every_run(db):
    for run in db.scalars(select(PayrollRun).order_by(PayrollRun.run_id)):
        info = compare_with_posted(db, run.run_id)
        assert info["posted"] and info["matches_posted"] is True, run.run_id


def test_total_debits_are_the_employer_cost_and_net_pay_is_credited_to_2100(db):
    for run in db.scalars(select(PayrollRun)):
        lines = build_payroll_lines(db, run.run_id)
        assert sum(l.debit for l in lines) == sum(l.credit for l in lines) == run.total_employer_cost, run.run_id
        assert sum(l.credit for l in lines if l.account_code == "2100") == run.total_net, run.run_id


def test_expenses_are_debited_per_department_to_accounts_5001_to_5005(db):
    lines = build_payroll_lines(db, "PR-2025-04")
    assert len(lines) == 43
    debits = [l for l in lines if l.debit > 0]
    assert {l.account_code for l in debits} <= {"5001", "5002", "5003", "5004", "5005"} and all(l.cost_center for l in debits)
    assert {l.cost_center for l in debits} == {f"D{n:02d}" for n in range(11)}
    assert [l.account_code for l in lines if l.credit > 0] == ["2100", "2110", "2120", "2130", "2140", "1300"]


def test_a_run_is_posted_from_the_engine_and_matches_the_official_lines(db):
    """Remove one run's entry from the ledger (bulk delete, as a rebuild would), post it from the engine, compare with the original."""
    original = db.scalar(select(JournalEntry).where(JournalEntry.source_type == "PAYROLL_RUN", JournalEntry.source_id == "PR-2026-09"))
    official = [(l.account_code, l.cost_center_department_id, l.debit, l.credit, l.line_description) for l in entry_lines(db, original.entry_id)]
    db.execute(delete(JournalLine).where(JournalLine.entry_id == original.entry_id))
    db.execute(delete(JournalEntry).where(JournalEntry.entry_id == original.entry_id))
    db.commit()
    assert compare_with_posted(db, "PR-2026-09")["posted"] is False

    entry = post_payroll_run(db, "PR-2026-09", "ACCOUNTANT")
    db.commit()
    mine = [(l.account_code, l.cost_center_department_id, l.debit, l.credit, l.line_description) for l in entry_lines(db, entry.entry_id)]
    assert mine == official  # same accounts, departments, amounts, order and wording
    assert entry.description == "Payroll posting PR-2026-09" and entry.entry_date.isoformat() == "2026-09-30" and entry.source_type == "PAYROLL_RUN"
    posted_run = db.get(PayrollRun, "PR-2026-09")

    assert posted_run.journal_entry_id == entry.entry_id
    assert posted_run.idempotency_key is not None
    assert entry.idempotency_key == posted_run.idempotency_key


def test_a_run_can_only_be_posted_once(client, auth_headers):
    r = client.post(
        "/ledger/payroll/PR-2025-04/post",
        headers=auth_headers("ACCOUNTANT"),
    )
    assert r.status_code == 409 and "already posted" in r.json()["detail"]


def test_preview_endpoint_and_404(client, auth_headers):
    headers = auth_headers("ACCOUNTANT")
    p = client.get(
        "/ledger/payroll/PR-2025-04/preview",
        headers=headers,
    ).json()
    assert p == {
        "run_id": "PR-2025-04",
        "posted": True,
        "entry_id": "JE-000105",
        "matches_posted": True,
        "engine_lines": 43,
    }
    assert client.get(
        "/ledger/payroll/PR-1999-01/preview",
        headers=headers,
    ).status_code == 404
    assert client.post(
        "/ledger/payroll/PR-1999-01/post",
        headers=headers,
    ).status_code == 404