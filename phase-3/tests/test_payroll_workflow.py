from fastapi import status
from sqlalchemy import select

def test_cannot_process_already_paid_run(client, auth_headers):
    response = client.post(
        "/payroll/runs/PR-2025-04/process",
        headers=auth_headers("HR"),
    )
    assert response.status_code == status.HTTP_409_CONFLICT


def test_cannot_approve_already_paid_run(client, auth_headers):
    response = client.post(
        "/payroll/runs/PR-2025-04/approve",
        headers=auth_headers("HR"),
    )
    assert response.status_code == status.HTTP_409_CONFLICT


def test_cannot_pay_already_paid_run(client, auth_headers):
    response = client.post(
        "/payroll/runs/PR-2025-04/pay",
        params={"paid_date": "2025-05-01"},
        headers=auth_headers("ACCOUNTANT"),
    )

    assert response.status_code == status.HTTP_409_CONFLICT


def test_reverse_paid_run(client, db, auth_headers):
    from app.models import JournalEntry, PayrollRun

    run = db.get(PayrollRun, "PR-2025-04")
    original_entry_id = run.journal_entry_id
    assert original_entry_id

    response = client.post(
        f"/payroll/runs/{run.run_id}/reverse",
        params={
            "reason": "Task 12 reversal test",
            "reversal_date": "2026-11-04",
        },
        headers=auth_headers("ACCOUNTANT"),
    )
    assert response.status_code == 200, response.text

    db.expire_all()
    assert db.get(PayrollRun, run.run_id).status == "REVERSED"

    reversal = db.query(JournalEntry).filter(
        JournalEntry.reverses_entry_id == original_entry_id
    ).one()
    assert reversal.total_debit == reversal.total_credit

def test_workflow_failure_rolls_back_database_changes(
    client, db, monkeypatch, auth_headers
):
    from app.errors import BusinessRuleError
    from app.models import PayrollRun
    from app.routers import payroll_workflow as router

    run_id = "PR-2025-04"
    original_status = db.get(PayrollRun, run_id).status

    def fail_after_mutation(session, requested_run_id):
        run = session.get(PayrollRun, requested_run_id)
        run.status = "DRAFT"
        session.flush()
        raise BusinessRuleError("Simulated posting failure", 409)

    monkeypatch.setattr(router.svc, "process_run", fail_after_mutation)

    response = client.post(
        f"/payroll/runs/{run_id}/process",
        headers=auth_headers("HR"),
    )

    assert response.status_code == 409
    db.expire_all()
    assert db.get(PayrollRun, run_id).status == original_status

def test_approval_failure_rolls_back_ledger_posting(
    client, db, monkeypatch, auth_headers
):
    from datetime import date
    from decimal import Decimal

    from sqlalchemy import select

    from app.errors import BusinessRuleError
    from app.models import JournalEntry, JournalLine, PayrollRun
    from app.routers import payroll_workflow as router

    run_id = "PR-2026-09"
    entry_id = "JE-RB-00001"

    run = db.get(PayrollRun, run_id)
    run.status = "PROCESSED"
    run.journal_entry_id = None
    run.approved_by = None
    run.approved_at = None
    db.commit()

    def fail_after_ledger_post(session, requested_run_id, *, approved_by):
        run = session.get(PayrollRun, requested_run_id)
        run.status = "APPROVED"
        run.journal_entry_id = entry_id
        run.approved_by = approved_by

        entry = JournalEntry(
            entry_id=entry_id,
            entry_date=date(2026, 9, 30),
            posting_period="2026-09",
            financial_year="2026-27",
            description="Simulated payroll posting",
            source_type="MANUAL",
            source_id="ROLLBACK-TEST",
            status="POSTED",
            total_debit=Decimal("1.00"),
            total_credit=Decimal("1.00"),
        )
        session.add(entry)
        session.flush()

        session.add(
            JournalLine(
                line_id="JL-RB-00001",
                entry_id=entry_id,
                line_no=1,
                account_code="5001",
                debit=Decimal("1.00"),
                credit=Decimal("0.00"),
                cost_center_department_id=None,
                line_description="Rollback test",
            )
        )
        session.flush()

        raise BusinessRuleError("Simulated failure after ledger posting", 409)

    monkeypatch.setattr(
        router.svc, "approve_run", fail_after_ledger_post
    )

    response = client.post(
        f"/payroll/runs/{run_id}/approve",
        headers=auth_headers("HR"),
    )

    assert response.status_code == 409

    db.expire_all()

    restored_run = db.get(PayrollRun, run_id)
    assert restored_run.status == "PROCESSED"
    assert restored_run.journal_entry_id is None
    assert restored_run.approved_by is None

    assert db.get(JournalEntry, entry_id) is None
    assert db.get(JournalLine, "JL-RB-00001") is None