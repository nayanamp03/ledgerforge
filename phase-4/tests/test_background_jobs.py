"""Task 16: the 18-month payroll as a background job with a progress endpoint."""
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import BackgroundJob
from app.services import jobs, payroll_run


def test_bulk_payroll_runs_as_a_job_and_matches_the_official_totals(client, auth_headers):
    h = auth_headers("HR")
    started = client.post("/payroll/bulk-runs", json={"run_ids": ["PR-2025-04", "PR-2025-05"]}, headers=h)
    assert started.status_code == 202
    body = started.json()
    assert body["status_url"] == f"/api/v1/jobs/{body['job_id']}" and started.headers["Location"] == body["status_url"]

    status = client.get(f"/jobs/{body['job_id']}", headers=h).json()  # eager mode: the job already finished
    assert status["status"] == "SUCCEEDED"
    assert status["progress"] == {"done": 2, "total": 2, "percent": 100.0}
    assert status["result"]["all_match_official"] is True
    assert [r["run_id"] for r in status["result"]["runs"]] == ["PR-2025-04", "PR-2025-05"]
    assert status["result"]["runs"][0]["employees"] == 386
    assert status["started_at"] and status["finished_at"] and status["error"] is None


def test_default_is_all_eighteen_months(client, auth_headers):
    h = auth_headers("ADMIN")
    job_id = client.post("/payroll/bulk-runs", headers=h).json()["job_id"]
    result = client.get(f"/jobs/{job_id}", headers=h).json()["result"]
    assert result["runs_calculated"] == 18 and result["employee_months"] == 7340 and result["all_match_official"] is True


def test_progress_moves_while_the_job_runs(db, auth_headers, monkeypatch):
    """The progress counter is written after every month, so another process can watch it."""
    from app.database import SessionLocal

    job = jobs.create_bulk_payroll_job(db, None, ["PR-2025-04", "PR-2025-05", "PR-2025-06"])
    db.commit()
    seen = []
    real = payroll_run.calculate_run

    def spy(session, run_id, *a, **k):
        with SessionLocal() as other:  # a different connection = what the progress endpoint would see
            seen.append(other.get(BackgroundJob, job.job_id).done)
        return real(session, run_id, *a, **k)

    monkeypatch.setattr(payroll_run, "calculate_run", spy)
    jobs.run_bulk_payroll(job.job_id)
    assert seen == [0, 1, 2]
    db.expire_all()
    assert db.get(BackgroundJob, job.job_id).done == 3


def test_unknown_run_is_refused_before_anything_is_queued(client, auth_headers, db):
    r = client.post("/payroll/bulk-runs", json={"run_ids": ["PR-1999-01"]}, headers=auth_headers("HR"))
    assert r.status_code == 422 and "PR-1999-01" in r.json()["detail"]
    assert db.scalars(select(BackgroundJob)).all() == []


def test_a_second_bulk_job_is_refused_while_one_is_active(client, auth_headers, db):
    db.add(BackgroundJob(job_id="active-job", kind=jobs.BULK_PAYROLL, status="RUNNING", total=18, done=3, params="{}"))
    db.commit()
    r = client.post("/payroll/bulk-runs", headers=auth_headers("HR"))
    assert r.status_code == 409 and "active-job" in r.json()["detail"]


def test_a_dead_job_does_not_block_new_ones_forever(client, auth_headers, db):
    old = datetime.now(timezone.utc) - timedelta(hours=2)
    db.add(BackgroundJob(job_id="dead-job", kind=jobs.BULK_PAYROLL, status="RUNNING", total=18, done=3, params="{}", created_at=old))
    db.commit()
    assert client.post("/payroll/bulk-runs", json={"run_ids": ["PR-2025-04"]}, headers=auth_headers("HR")).status_code == 202


def test_a_failing_job_is_marked_failed_with_the_reason(db, monkeypatch):
    job = jobs.create_bulk_payroll_job(db, None, ["PR-2025-04"])
    db.commit()

    def boom(*_a, **_k):
        raise RuntimeError("engine exploded")

    monkeypatch.setattr(payroll_run, "calculate_run", boom)
    jobs.run_bulk_payroll(job.job_id)
    db.expire_all()
    failed = db.get(BackgroundJob, job.job_id)
    assert failed.status == "FAILED" and "engine exploded" in failed.error and failed.finished_at is not None
    assert jobs.job_view(failed)["progress"]["percent"] == 0.0


def test_job_endpoints_need_hr_or_admin(client, auth_headers):
    assert client.post("/payroll/bulk-runs", headers=auth_headers("EMPLOYEE", "EMP-0002")).status_code == 403
    assert client.post("/payroll/bulk-runs", headers=auth_headers("ACCOUNTANT")).status_code == 403
    assert client.get("/jobs", headers=auth_headers("EMPLOYEE", "EMP-0002")).status_code == 403
    assert client.get("/jobs/nope").status_code == 401


def test_unknown_job_is_404_and_jobs_are_listed_newest_first(client, auth_headers):
    h = auth_headers("HR")
    assert client.get("/jobs/does-not-exist", headers=h).status_code == 404
    first = client.post("/payroll/bulk-runs", json={"run_ids": ["PR-2025-04"]}, headers=h).json()["job_id"]
    second = client.post("/payroll/bulk-runs", json={"run_ids": ["PR-2025-05"]}, headers=h).json()["job_id"]
    listed = client.get("/jobs", headers=h)
    assert [j["job_id"] for j in listed.json()][:2] == [second, first]
    assert listed.headers["X-Total-Count"] == "2"


def test_the_job_only_reads_it_never_changes_payroll_runs(client, auth_headers, db):
    from app.models import PayrollRun

    before = [(r.run_id, r.status, r.total_net) for r in db.scalars(select(PayrollRun).order_by(PayrollRun.run_id))]
    client.post("/payroll/bulk-runs", json={"run_ids": ["PR-2025-04"]}, headers=auth_headers("HR"))
    db.expire_all()
    after = [(r.run_id, r.status, r.total_net) for r in db.scalars(select(PayrollRun).order_by(PayrollRun.run_id))]
    assert before == after


def test_result_json_is_valid_decimal_text(db):
    job = jobs.create_bulk_payroll_job(db, None, ["PR-2025-04"])
    db.commit()
    jobs.run_bulk_payroll(job.job_id)
    db.expire_all()
    data = json.loads(db.get(BackgroundJob, job.job_id).result)
    assert data["runs"][0]["net_pay"] == "46035111.16"
