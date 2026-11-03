from fastapi import status
from sqlalchemy import select

HR = {"X-Role": "HR", "X-Employee-Id": "U-0099"}
FINANCE = {"X-Role": "ACCOUNTANT", "X-Employee-Id": "U-0099"}


def test_cannot_process_already_paid_run(client):
    response = client.post(
        "/payroll/runs/PR-2025-04/process", headers=HR
    )
    assert response.status_code == status.HTTP_409_CONFLICT


def test_cannot_approve_already_paid_run(client):
    response = client.post(
        "/payroll/runs/PR-2025-04/approve", headers=HR
    )
    assert response.status_code == status.HTTP_409_CONFLICT


def test_cannot_pay_already_paid_run(client):
    response = client.post(
        "/payroll/runs/PR-2025-04/pay",
        params={"paid_date": "2025-05-01"},
        headers=FINANCE,
    )
    assert response.status_code == status.HTTP_409_CONFLICT


def test_reverse_paid_run(client, db):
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
        headers=FINANCE,
    )
    assert response.status_code == 200, response.text

    db.expire_all()
    assert db.get(PayrollRun, run.run_id).status == "REVERSED"

    reversal = db.query(JournalEntry).filter(
        JournalEntry.reverses_entry_id == original_entry_id
    ).one()
    assert reversal.total_debit == reversal.total_credit

def test_workflow_failure_rolls_back_database_changes(client, db, monkeypatch):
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
        headers={"X-Role": "HR"},
    )

    assert response.status_code == 409
    db.expire_all()
    assert db.get(PayrollRun, run_id).status == original_status
