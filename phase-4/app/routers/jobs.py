from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import BackgroundJob
from ..security import Caller, require_hr
from ..services import jobs as svc

router = APIRouter(tags=["background jobs"], dependencies=[Depends(require_hr)])


class BulkPayrollRequest(BaseModel):
    run_ids: list[str] | None = Field(None, description="Payroll runs to calculate. Leave empty for all 18 months.",
                                      examples=[["PR-2025-04", "PR-2025-05"]])


@router.post("/payroll/bulk-runs", status_code=202, summary="Start the 18-month payroll as a background job")
def start_bulk_payroll(response: Response, body: BulkPayrollRequest | None = None, caller: Caller = Depends(require_hr),
                       db: Session = Depends(get_db)):
    """Returns at once with a job id. Follow the progress at `status_url` (GET /api/v1/jobs/{job_id})."""
    from ..worker import bulk_payroll_task

    job = svc.create_bulk_payroll_job(db, caller.user_id, body.run_ids if body else None)
    db.commit()  # the job row must be visible to the worker BEFORE the message is sent
    bulk_payroll_task.delay(job.job_id)
    db.refresh(job)
    response.headers["Location"] = f"/api/v1/jobs/{job.job_id}"
    return {"job_id": job.job_id, "status": job.status, "total": job.total, "status_url": f"/api/v1/jobs/{job.job_id}"}


@router.get("/jobs/{job_id}", summary="Progress and result of a background job")
def job_status(job_id: str, db: Session = Depends(get_db)):
    return svc.job_view(svc.get_job(db, job_id))


@router.get("/jobs", summary="Recent background jobs, newest first")
def list_jobs(response: Response, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
              db: Session = Depends(get_db)):
    total = db.scalar(select(func.count()).select_from(BackgroundJob))
    rows = db.scalars(select(BackgroundJob).order_by(BackgroundJob.created_at.desc()).limit(page_size).offset((page - 1) * page_size)).all()
    response.headers["X-Total-Count"] = str(total)
    return [svc.job_view(j) for j in rows]
