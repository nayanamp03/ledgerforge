"""Task 19: build app/openapi_examples.json with a REAL example for every endpoint.

For each GET endpoint the script calls the running application on the seeded database and stores a shortened copy of
the real answer. For every endpoint it also stores a copy-paste curl command, and for endpoints that take a body, a
realistic request body. app/openapi_examples.py then merges the file into the /docs page.

    python -m scripts.generate_openapi_examples       # needs a seeded database (DATABASE_URL) and the 4 demo roles"""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from urllib.parse import urlencode

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.database import SessionLocal
from app.main import app
from app.models import BackgroundJob, Expense, Invoice, LeaveRequest, TaxSlab, User
from app.security import create_access_token, hash_password

OUT = Path(__file__).resolve().parents[1] / "app" / "openapi_examples.json"

BODIES = {
    ("POST", "/api/v1/auth/login"): {"email": "hr@ledgerforge.local", "password": "your-password"},
    ("POST", "/api/v1/employees"): {"first_name": "Asha", "last_name": "Nair", "work_email": "asha.nair@znova-demo.example",
        "hire_date": "2026-11-02", "department_id": "D08", "role_id": "R047", "manager_id": "EMP-0002", "employment_type": "Permanent",
        "work_location": "Chennai", "work_mode": "Hybrid"},
    ("PATCH", "/api/v1/employees/{employee_id}"): {"work_location": "Pune", "work_mode": "Remote"},
    ("POST", "/api/v1/employees/{employee_id}/salary/revisions"): {"effective_from": "2026-04-01", "new_annual_fixed": "1800000",
        "reason": "Annual appraisal"},
    ("POST", "/api/v1/leave-requests"): {"employee_id": "EMP-0004", "leave_type_code": "CL", "start_date": "2026-12-21",
        "end_date": "2026-12-22", "reason": "Family function"},
    ("POST", "/api/v1/ledger/entries"): {"entry_date": "2026-11-17", "description": "Office supplies paid in cash", "lines": [
        {"account_code": "5101", "debit": "1500.00", "credit": "0"}, {"account_code": "1000", "debit": "0", "credit": "1500.00"}]},
    ("POST", "/api/v1/ledger/entries/{entry_id}/reverse"): {"reason": "Posted to the wrong account", "entry_date": "2026-11-18"},
    ("POST", "/api/v1/invoices"): {"client_id": "CL-001", "invoice_date": "2026-11-17", "due_date": "2026-12-17", "po_number": "PO-7781",
        "items": [{"description": "Platform engineering, November", "quantity": "160", "unit_price": "2500", "revenue_account": "4001"}]},
    ("POST", "/api/v1/invoices/{invoice_id}/payments"): {"amount": "50000.00", "payment_date": "2026-11-20", "payment_mode": "NEFT",
        "reference_no": "UTR2026112012345"},
    ("POST", "/api/v1/invoices/{invoice_id}/cancel"): {"reason": "Raised against the wrong client", "cancel_date": "2026-11-18"},
    ("POST", "/api/v1/expenses"): {"expense_date": "2026-11-10", "category_account": "5101", "vendor_id": "V-001", "bill_reference": "BILL-2291",
        "description": "Cloud hosting, November", "amount_excl_gst": "42000.00", "gst_rate_percent": "18", "due_date": "2026-12-10"},
    ("POST", "/api/v1/expenses/{expense_id}/payments"): {"paid_date": "2026-11-25", "payment_mode": "NEFT"},
    ("PUT", "/api/v1/tax/slabs/{slab_id}"): {"effective_from": "2027-04-01", "rate_percent": "10", "reason": "Budget 2027 change"},
    ("PUT", "/api/v1/tax/parameters/{parameter}"): {"value": "75000", "effective_from": "2027-04-01", "reason": "Budget 2027 change"},
    ("POST", "/api/v1/payroll/bulk-runs"): {"run_ids": ["PR-2025-04", "PR-2025-05"]},
}


def shorten(value, depth=0):
    if isinstance(value, list):
        return [shorten(v, depth + 1) for v in value[:2]]
    if isinstance(value, dict):
        return {k: shorten(v, depth + 1) for k, v in value.items()}
    if isinstance(value, str) and len(value) > 160:
        return value[:157] + "..."
    return value


def sample_values() -> dict:
    with SessionLocal() as db:
        return {
            "employee_id": "EMP-0002", "department_id": "D08", "run_id": "PR-2025-04", "month": "2025-09", "account_code": "1100",
            "entry_id": "JE-000105", "client_id": "CL-001", "kind": "pf", "parameter": "standard_deduction",
            "slab_id": db.scalar(select(TaxSlab.slab_id).order_by(TaxSlab.slab_id).limit(1)),
            "leave_request_id": db.scalar(select(LeaveRequest.leave_request_id).order_by(LeaveRequest.leave_request_id).limit(1)),
            "invoice_id": db.scalar(select(Invoice.invoice_id).where(Invoice.status == "SENT").order_by(Invoice.invoice_id).limit(1)),
            "expense_id": db.scalar(select(Expense.expense_id).order_by(Expense.expense_id).limit(1)),
            "job_id": db.scalar(select(BackgroundJob.job_id).order_by(BackgroundJob.created_at.desc()).limit(1)) or str(uuid.uuid4()),
        }


QUERY_SAMPLES = {
    "GET /api/v1/employees": {"q": "sharma", "page_size": 2},
    "GET /api/v1/leave-requests": {"status": "Pending", "page_size": 2},
    "GET /api/v1/invoices": {"status": "SENT", "page_size": 2},
    "GET /api/v1/ledger/entries": {"source_type": "PAYROLL_RUN", "from_date": "2025-04-01", "to_date": "2025-06-30", "page_size": 2},
    "GET /api/v1/ledger/accounts/{account_code}/balance": {"as_of": "2025-09-30"},
    "GET /api/v1/ledger/trial-balance": {"as_of": "2025-09-30"},
    "GET /api/v1/employees/{employee_id}/salary": {"on": "2025-09-30"},
    "GET /api/v1/departments/{department_id}/members": {"on": "2025-09-30"},
    "GET /api/v1/tax/slabs": {"financial_year": "FY2025-26"},
    "GET /api/v1/tax/breakdown": {"monthly_fixed_gross": 100000, "on": "2025-09-30"},
    "GET /api/v1/reports/trial-balance": {"from_date": "2025-04-01", "to_date": "2025-09-30"},
    "GET /api/v1/reports/profit-and-loss": {"from_date": "2025-04-01", "to_date": "2025-09-30"},
    "GET /api/v1/reports/balance-sheet": {"as_of": "2025-09-30"},
    "GET /api/v1/employees/{employee_id}/attendance": {"month": "2025-09"},
    "GET /api/v1/employees/{employee_id}/attendance/summary": {"month": "2025-09"},
    "GET /api/v1/exports/employees": {"format": "csv", "hired_from": "2024-01-01"},
    "GET /api/v1/exports/payroll": {"format": "csv", "run_id": "PR-2025-04"},
    "GET /api/v1/exports/ledger": {"format": "csv", "from_date": "2025-04-01", "to_date": "2025-04-30"},
    "GET /api/v1/reports/statutory/{run_id}/{kind}": {"format": "json"},
    "GET /api/v1/payroll/runs": {"page_size": 2},
    "GET /api/v1/departments": {"page_size": 2},
}
WRITE_QUERY = {
    "POST /api/v1/payroll/runs/{run_id}/pay": {"paid_date": "2025-05-01"},
    "POST /api/v1/payroll/runs/{run_id}/reverse": {"reason": "Wrong attendance file", "reversal_date": "2025-05-05"},
    "DELETE /api/v1/employees/{employee_id}": {"exit_date": "2026-11-30"},
    "POST /api/v1/invoices/mark-overdue": {"as_of": "2026-11-17"},
}


def fill(path: str, values: dict) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: str(values[m.group(1)]), path)


def main() -> None:
    values = sample_values()
    with SessionLocal.begin() as db:
        admin = db.scalar(select(User).where(User.role == "ADMIN"))
        if admin is None:
            admin = User(user_id=str(uuid.uuid4()), email="docs-example-admin@ledgerforge.local", password_hash=hash_password(uuid.uuid4().hex),
                         role="ADMIN", is_active=True)
            db.add(admin)
        token = create_access_token(admin)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {token}"}
    examples = {}
    for path, item in app.openapi()["paths"].items():
        for method, op in item.items():
            method = method.upper()
            key = f"{method} {path}"
            query = QUERY_SAMPLES.get(key) or WRITE_QUERY.get(key) or {}
            # required query parameters without a sample would make the call fail: fill from the spec examples
            real_path = fill(path, values)
            url = real_path + ("?" + urlencode(query) if query else "")
            body = BODIES.get((method, path))
            if path in ("/api/v1/auth/login",):
                curl = f'curl -X POST "$BASE{real_path}" -H "Content-Type: application/json" -d \'{json.dumps(body)}\''
            else:
                curl = f'curl -X {method} "$BASE{url}" -H "Authorization: Bearer $TOKEN"'
                if body is not None:
                    curl += f' -H "Content-Type: application/json" -d \'{json.dumps(body)}\''
            entry = {"curl": curl}
            if body is not None:
                entry["request"] = body
            if method == "GET":
                r = client.get(url, headers=None if path.endswith("/health") else headers)
                ctype = r.headers.get("content-type", "")
                if r.status_code == 200 and "json" in ctype:
                    entry["response"] = shorten(r.json())
                elif r.status_code == 200:
                    entry["response_note"] = f"Returns a file ({ctype.split(';')[0]}), for example: {r.text[:140]!r}" if "text" in ctype else f"Returns a file ({ctype.split(';')[0]})."
                else:
                    print(f"WARNING {key} -> HTTP {r.status_code} {r.text[:100]}")
            examples[key] = entry
    OUT.write_text(json.dumps(examples, indent=1, default=str), encoding="utf-8")
    print(f"wrote {OUT} with {len(examples)} endpoint examples")


if __name__ == "__main__":
    main()
