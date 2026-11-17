"""Celery worker. Start it with:  celery -A app.worker.celery_app worker --loglevel=INFO

Redis is only the *message queue*. Job state and results are stored in the database (table background_jobs),
so no Celery result backend is needed."""
from celery import Celery

from .config import settings
from .logging_config import setup_logging

celery_app = Celery("ledgerforge", broker=settings.celery_broker_url or "memory://")
celery_app.conf.update(
    task_always_eager=settings.celery_always_eager,
    task_eager_propagates=False,
    task_ignore_result=True,
    task_acks_late=True,  # a job is only removed from the queue after the worker finished it
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    worker_hijack_root_logger=False,
)


@celery_app.task(name="payroll.bulk_run")
def bulk_payroll_task(job_id: str) -> None:
    setup_logging()
    from .services import jobs

    jobs.run_bulk_payroll(job_id)
