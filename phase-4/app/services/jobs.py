"""Background jobs (Task 16).

The API only *creates a job row and puts a message on the queue*. A worker process does the heavy work and
writes its progress (done / total) into the `background_jobs` table after every step. The progress endpoint
just reads that row, so it works no matter which API process answers.
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..errors import BusinessRuleError, not_found
from ..models import BackgroundJob, PayrollRun
from . import payroll_run

log = logging.getLogger("ledgerforge.jobs")

BULK_PAYROLL = "bulk_payroll_calculation"
STALE_AFTER = timedelta(minutes=30)  # a job that has been RUNNING this long with no finish is treated as dead


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:  # SQLite returns naive datetimes
        return value.replace(tzinfo=timezone.utc)
    return value


def get_job(db: Session, job_id: str) -> BackgroundJob:
    job = db.get(BackgroundJob, job_id)
    if job is None:
        raise not_found(f"Job {job_id}")
    return job


def create_bulk_payroll_job(db: Session, requested_by: str | None, run_ids: list[str] | None) -> BackgroundJob:
    """Create the job row. Refuses a second bulk job while a fresh one is still queued or running."""
    active = db.scalars(
        select(BackgroundJob).where(BackgroundJob.kind == BULK_PAYROLL, BackgroundJob.status.in_(["QUEUED", "RUNNING"]))
    ).all()
    for other in active:
        if _now() - _aware(other.created_at) < STALE_AFTER:
            raise BusinessRuleError(f"A bulk payroll job is already {other.status.lower()}: {other.job_id}", 409)

    all_ids = [r for (r,) in db.execute(select(PayrollRun.run_id).order_by(PayrollRun.run_id))]
    chosen = all_ids if not run_ids else run_ids
    unknown = sorted(set(chosen) - set(all_ids))
    if unknown:
        raise BusinessRuleError(f"Unknown payroll run(s): {unknown}", 422)
    job = BackgroundJob(
        job_id=str(uuid.uuid4()), kind=BULK_PAYROLL, status="QUEUED", total=len(chosen), done=0,
        params=json.dumps({"run_ids": chosen}), requested_by=requested_by,
    )
    db.add(job)
    db.flush()
    return job


def job_view(job: BackgroundJob) -> dict:
    percent = 100.0 if job.status == "SUCCEEDED" else (round(100.0 * job.done / job.total, 1) if job.total else 0.0)
    return {
        "job_id": job.job_id, "kind": job.kind, "status": job.status,
        "progress": {"done": job.done, "total": job.total, "percent": percent},
        "result": json.loads(job.result) if job.result else None,
        "error": job.error,
        "created_at": job.created_at, "started_at": job.started_at, "finished_at": job.finished_at,
    }


def run_bulk_payroll(job_id: str) -> None:
    """The worker's job: calculate every payroll run with the engine and compare it with the official totals.

    It READS the data only (nothing is posted), so it is safe to run any number of times.
    Progress is committed after each month so the progress endpoint moves while the job runs."""
    with SessionLocal() as db:
        job = db.get(BackgroundJob, job_id)
        if job is None:
            raise LookupError(f"job {job_id} not found")
        job.status, job.started_at, job.done, job.error = "RUNNING", _now(), 0, None
        db.commit()
        run_ids = json.loads(job.params)["run_ids"]
        results: list[dict] = []
        try:
            for run_id in run_ids:
                run = payroll_run.get_run(db, run_id)
                rows = [r for _role, r in payroll_run.calculate_run(db, run_id)]
                zero = Decimal(0)
                gross = sum((r.gross_pay for r in rows), zero)
                deductions = sum((r.total_deductions for r in rows), zero)
                net = sum((r.net_pay for r in rows), zero)
                cost = sum((r.employer_cost for r in rows), zero)
                results.append({
                    "run_id": run_id, "employees": len(rows), "gross_pay": str(gross), "total_deductions": str(deductions),
                    "net_pay": str(net), "employer_cost": str(cost),
                    "matches_official": (len(rows) == run.employees_paid and gross == run.total_gross
                                         and deductions == run.total_deductions and net == run.total_net
                                         and cost == run.total_employer_cost),
                })
                job.done = len(results)
                db.commit()
                log.info("bulk payroll step", extra={"job_id": job_id, "run_id": run_id, "done": job.done, "total": job.total})
            job.result = json.dumps({
                "runs": results, "runs_calculated": len(results),
                "all_match_official": all(r["matches_official"] for r in results),
                "employee_months": sum(r["employees"] for r in results),
            })
            job.status = "SUCCEEDED"
        except Exception as exc:  # noqa: BLE001 - any failure must end up on the job row, not get lost in the worker
            db.rollback()
            job = db.get(BackgroundJob, job_id)
            job.status, job.error = "FAILED", f"{type(exc).__name__}: {exc}"[:1000]
            log.exception("bulk payroll failed", extra={"job_id": job_id})
        job.finished_at = _now()
        db.commit()
