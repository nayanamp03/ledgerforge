"""Invoice, payment and receivables endpoints (Task 10 / LF-10)."""
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..errors import not_found
from ..models import Invoice
from ..schemas import (
    CancelIn, InvoiceDetail, InvoiceIn, InvoiceOut, Page, PaymentIn, PaymentOut, ReceivableRow, ReconciliationOut, UserActionIn,
)
from ..services import invoices as svc

router = APIRouter(tags=["invoices"])


def _detail(db: Session, inv: Invoice) -> InvoiceDetail:
    return InvoiceDetail(**InvoiceOut.model_validate(inv).model_dump(), items=svc.items_of(db, inv.invoice_id), payments=svc.payments_of(db, inv.invoice_id))


def _commit(db: Session, work):
    try:
        result = work()
        db.commit()
        return result
    except Exception:
        db.rollback()  # all or nothing: a refused step leaves no half-posted invoice
        raise


@router.post("/invoices", response_model=InvoiceDetail, status_code=201, summary="Create a DRAFT invoice (not posted, nothing owed yet)")
def create_invoice(body: InvoiceIn, db: Session = Depends(get_db)):
    items = [svc.ItemIn(i.description, i.quantity, i.unit_price, i.revenue_account) for i in body.items]
    inv = _commit(db, lambda: svc.create_invoice(db, body.client_id, body.invoice_date, items, body.created_by, body.po_number))
    return _detail(db, inv)


@router.get("/invoices", response_model=Page[InvoiceOut], summary="List invoices")
def list_invoices(
    status: str | None = Query(None, description="DRAFT, SENT, PARTIALLY_PAID, PAID, OVERDUE or CANCELLED"),
    client_id: str | None = Query(None, max_length=10),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    stmt = select(Invoice)
    if status:
        stmt = stmt.where(Invoice.status == status.upper())
    if client_id:
        stmt = stmt.where(Invoice.client_id == client_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(stmt.order_by(Invoice.invoice_id).limit(page_size).offset((page - 1) * page_size)).all()
    return Page[InvoiceOut](items=items, total=total, page=page, page_size=page_size, pages=-(-total // page_size))


@router.post("/invoices/mark-overdue", summary="Open invoices past their due date become OVERDUE")
def mark_overdue(on: date | None = Query(None, description="Defaults to today"), db: Session = Depends(get_db)):
    changed = _commit(db, lambda: svc.mark_overdue(db, on or date.today()))
    return {"marked_overdue": changed}


@router.get("/invoices/{invoice_id}", response_model=InvoiceDetail, summary="One invoice with its lines and receipts")
def get_invoice(invoice_id: str, db: Session = Depends(get_db)):
    inv = db.get(Invoice, invoice_id)
    if inv is None:
        raise not_found("Invoice")
    return _detail(db, inv)


@router.post("/invoices/{invoice_id}/send", response_model=InvoiceDetail, summary="Send a DRAFT: posts it (debit receivable, credit income and GST)")
def send_invoice(invoice_id: str, body: UserActionIn, db: Session = Depends(get_db)):
    inv = _commit(db, lambda: svc.send_invoice(db, invoice_id, body.created_by))
    return _detail(db, inv)


@router.post("/invoices/{invoice_id}/payments", response_model=PaymentOut, status_code=201, summary="Record money received (debit bank, credit receivable)")
def record_payment(invoice_id: str, body: PaymentIn, db: Session = Depends(get_db)):
    return _commit(db, lambda: svc.record_payment(db, invoice_id, body.payment_date, body.amount, body.payment_mode, body.reference_no, body.received_by))


@router.post("/invoices/{invoice_id}/cancel", response_model=InvoiceDetail, summary="Cancel an invoice (a posted one is reversed, never edited)")
def cancel_invoice(invoice_id: str, body: CancelIn, db: Session = Depends(get_db)):
    inv = _commit(db, lambda: svc.cancel_invoice(db, invoice_id, body.created_by, body.reason, body.entry_date))
    return _detail(db, inv)


@router.get("/receivables", response_model=list[ReceivableRow], summary="Who owes what: open invoices per client")
def get_receivables(db: Session = Depends(get_db)):
    return svc.receivables(db)


@router.get("/receivables/reconciliation", response_model=ReconciliationOut, summary="Check 3: ledger receivable equals the open invoices")
def get_reconciliation(db: Session = Depends(get_db)):
    return svc.reconcile_receivables(db)


@router.get("/receivables/{client_id}", response_model=list[InvoiceOut], summary="One client's open invoices")
def get_client_receivables(client_id: str, db: Session = Depends(get_db)):
    return svc.client_open_invoices(db, client_id)
