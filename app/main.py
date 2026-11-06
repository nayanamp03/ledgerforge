from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .errors import BusinessRuleError

from .routers import attendance, auth, departments, employees, expenses, invoices, leave, ledger, payroll, payslips, salary, payroll_workflow, tax, statutory_reports, financial_reports

app = FastAPI(
    title="LedgerForge API",
    version="0.5.0",
    description="Payroll, accounting and employee data engine for Zenith Nova Technologies",
)


@app.exception_handler(BusinessRuleError)
async def business_rule_handler(_request: Request, exc: BusinessRuleError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


@app.get("/health", tags=["system"])
def health():
    return {"status": "ok", "service": "ledgerforge"}


app.include_router(departments.router)
app.include_router(employees.router)
app.include_router(salary.router)
# LF-06 onwards: include your attendance, payroll, ledger routers here.
app.include_router(attendance.router)
app.include_router(leave.router)
app.include_router(payroll.router)
app.include_router(payslips.router)
app.include_router(ledger.router)
app.include_router(payroll_workflow.router)
app.include_router(invoices.router)
app.include_router(expenses.router)
app.include_router(auth.router)
app.include_router(tax.router)
app.include_router(statutory_reports.router)
app.include_router(financial_reports.router)
