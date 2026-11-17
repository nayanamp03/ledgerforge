import logging

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import API_PREFIX, API_VERSION, settings
from .database import get_db
from .errors import BusinessRuleError
from . import openapi_examples
from .logging_config import request_logging_middleware, setup_logging
from .routers import (
    attendance, auth, departments, employees, exports, expenses, financial_reports, invoices, jobs, leave, ledger,
    payroll, payroll_workflow, payslips, salary, statutory_reports, tax,
)

setup_logging()
log = logging.getLogger("ledgerforge")

app = FastAPI(
    title="LedgerForge API",
    version=API_VERSION,
    description="Payroll, accounting and employee data engine for Zenith Nova Technologies. "
                "All business endpoints live under `/api/v1`. Open `/ui` for the small web interface.",
)
app.middleware("http")(request_logging_middleware)


@app.exception_handler(BusinessRuleError)
async def business_rule_handler(_request: Request, exc: BusinessRuleError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


def health_check(db: Session = Depends(get_db)):
    """Healthy only if the database answers. Returns 503 (not 200) when it does not, so load balancers react."""
    try:
        db.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        log.exception("health check: database unreachable")
        return JSONResponse(status_code=503, content={
            "status": "degraded", "database": "error", "service": "ledgerforge", "version": API_VERSION})
    return {"status": "ok", "database": "ok", "service": "ledgerforge", "version": API_VERSION,
            "environment": settings.environment}


# /health at the root is for containers and hosts; /api/v1/health is the same check inside the versioned API.
app.add_api_route("/health", health_check, methods=["GET"], tags=["system"], summary="Liveness + database check")

api_v1 = APIRouter(prefix=API_PREFIX)
api_v1.add_api_route("/health", health_check, methods=["GET"], tags=["system"], summary="Liveness + database check")
for module in (departments, employees, salary, attendance, leave, payroll, payslips, ledger, payroll_workflow, invoices,
               expenses, auth, tax, statutory_reports, financial_reports, jobs, exports):
    api_v1.include_router(module.router)
app.include_router(api_v1)

from .ui import router as ui_router  # noqa: E402  (small web interface, Task 17)

app.include_router(ui_router)
openapi_examples.install(app)
