from __future__ import annotations

import csv
import io
import tempfile
from datetime import date
from decimal import Decimal
from typing import Iterator, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse, StreamingResponse
from openpyxl import Workbook
from sqlalchemy import select

from ..database import SessionLocal
from ..models import Employee, JournalEntry, JournalLine, PayrollItem, PayrollRun
from ..security import require_finance, require_hr, require_roles

router = APIRouter(prefix="/exports", tags=["exports"])
Fmt = Literal["csv", "xlsx"]
CHUNK = 2000

EMPLOYEE_COLUMNS = ["employee_id", "first_name", "last_name", "full_name", "work_email", "hire_date", "exit_date",
                    "employment_status", "employment_type", "department_id", "role_id", "manager_id", "work_location",
                    "work_mode", "pf_applicable", "esi_applicable", "created_at"]  # no date_of_birth: sensitive
PAYROLL_COLUMNS = [c.name for c in PayrollItem.__table__.columns]
LEDGER_COLUMNS = ["entry_id", "entry_date", "posting_period", "source_type", "source_id", "status", "line_id", "line_no",
                  "account_code", "debit", "credit", "cost_center_department_id", "line_description"]


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


def _stream(columns: list[str], stmt, fmt: Fmt, filename: str):
    """stmt yields rows whose attribute names match `columns`."""

    def rows() -> Iterator[list]:
        # Plain LIMIT/OFFSET batches, NOT a server-side cursor: hosted databases behind a connection pooler
        # (for example Neon's "-pooler" address) do not support server-side cursors and return nothing.
        with SessionLocal() as db:
            offset = 0
            while True:
                batch = db.execute(stmt.limit(CHUNK).offset(offset)).all()
                if not batch:
                    break
                for row in batch:
                    yield [_cell(getattr(row, c)) for c in columns]
                offset += CHUNK

    headers = {"Content-Disposition": f'attachment; filename="{filename}.{fmt}"', "Cache-Control": "no-store"}
    if fmt == "csv":
        def csv_chunks() -> Iterator[str]:
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(columns)
            for i, r in enumerate(rows(), start=1):
                writer.writerow(r)
                if i % CHUNK == 0:
                    yield buf.getvalue()
                    buf.seek(0), buf.truncate()
            yield buf.getvalue()

        return StreamingResponse(csv_chunks(), media_type="text/csv; charset=utf-8", headers=headers)

    wb = Workbook(write_only=True)  # write-only mode keeps memory flat
    ws = wb.create_sheet(filename[:31])
    ws.append(columns)
    for r in rows():
        ws.append(r)
    tmp = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False)
    wb.save(tmp.name)
    return FileResponse(tmp.name, filename=f"{filename}.xlsx", headers={"Cache-Control": "no-store"},
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.get("/employees", summary="Employees as CSV or Excel (no date of birth)", dependencies=[Depends(require_hr)])
def export_employees(
    format: Fmt = Query("csv"),
    hired_from: date | None = Query(None, description="Hired on or after, e.g. 2023-01-01"),
    hired_to: date | None = Query(None, description="Hired on or before"),
    since: date | None = Query(None, description="Incremental: only people created or who left on/after this date"),
):
    stmt = select(*[getattr(Employee, c) for c in EMPLOYEE_COLUMNS]).order_by(Employee.employee_id)
    if hired_from:
        stmt = stmt.where(Employee.hire_date >= hired_from)
    if hired_to:
        stmt = stmt.where(Employee.hire_date <= hired_to)
    if since:
        stmt = stmt.where((Employee.created_at >= since) | (Employee.exit_date >= since))
    return _stream(EMPLOYEE_COLUMNS, stmt, format, "employees")


@router.get("/payroll", summary="Payroll rows (one per employee per month) as CSV or Excel",
            dependencies=[Depends(require_roles("HR", "ADMIN", "ACCOUNTANT"))])
def export_payroll(
    format: Fmt = Query("csv"),
    from_date: date | None = Query(None, description="Months starting on or after this date"),
    to_date: date | None = Query(None, description="Months starting on or before this date"),
    run_id: str | None = Query(None, max_length=12, examples=["PR-2025-04"]),
    since: date | None = Query(None, description="Incremental: only runs created or approved on/after this date"),
):
    stmt = select(*[getattr(PayrollItem, c) for c in PAYROLL_COLUMNS]).order_by(PayrollItem.run_id, PayrollItem.employee_id)
    if from_date:
        stmt = stmt.where(PayrollItem.period_start >= from_date)
    if to_date:
        stmt = stmt.where(PayrollItem.period_start <= to_date)
    if run_id:
        stmt = stmt.where(PayrollItem.run_id == run_id)
    if since:
        text_day = since.isoformat()  # created_at / approved_at are "YYYY-MM-DD HH:MM:SS" text, so text comparison works
        changed = select(PayrollRun.run_id).where((PayrollRun.created_at >= text_day) | (PayrollRun.approved_at >= text_day))
        stmt = stmt.where(PayrollItem.run_id.in_(changed))
    return _stream(PAYROLL_COLUMNS, stmt, format, "payroll")


@router.get("/ledger", summary="Journal lines (with their entry header) as CSV or Excel", dependencies=[Depends(require_finance)])
def export_ledger(
    format: Fmt = Query("csv"),
    from_date: date | None = Query(None, description="Entries dated on or after"),
    to_date: date | None = Query(None, description="Entries dated on or before"),
    since: date | None = Query(None, description="Incremental: only entries created on/after this date"),
):
    cols = [getattr(JournalEntry, c) for c in LEDGER_COLUMNS[:6]] + [getattr(JournalLine, c) for c in LEDGER_COLUMNS[6:]]
    stmt = select(*cols).join(JournalLine, JournalLine.entry_id == JournalEntry.entry_id).order_by(JournalEntry.entry_id, JournalLine.line_no)
    if from_date:
        stmt = stmt.where(JournalEntry.entry_date >= from_date)
    if to_date:
        stmt = stmt.where(JournalEntry.entry_date <= to_date)
    if since:
        stmt = stmt.where(JournalEntry.created_at >= since.isoformat())
    return _stream(LEDGER_COLUMNS, stmt, format, "ledger")