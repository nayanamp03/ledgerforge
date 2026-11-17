from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Client, Invoice
from ..schemas import (CancelIn, ClientOut, InvoiceIn, InvoiceOut, Page, PaymentIn, PaymentOut, ReceivableOut, ReconciliationOut)
from ..security import Caller, require_finance
from ..services import invoicing as svc
from ..pagination import PageParams, page_params, paginate_list, paginate_select
from fastapi import Response

router = APIRouter(tags=["invoices"], dependencies=[Depends(require_finance)])


def who(caller: Caller) -> str:
    return caller.employee_id or caller.role


def invoice_out(db: Session, inv: Invoice) -> InvoiceOut:
    out = InvoiceOut.model_validate(inv)
    out.items = svc.invoice_items(db, inv.invoice_id)
    return out


def committed(db: Session, work):
    """Run `work`, commit, or roll everything back: an invoice and its ledger entry succeed or fail together."""
    try:
        result = work()
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


@router.get("/clients", response_model=list[ClientOut], summary="List clients")
def list_clients(response: Response, p: PageParams = Depends(page_params), db: Session = Depends(get_db)):
    return paginate_select(db, select(Client).order_by(Client.client_id), p, response)


@router.get("/clients/{client_id}", response_model=ClientOut, summary="One client")
def get_client(client_id: str, db: Session = Depends(get_db)):
    return svc.get_client(db, client_id)


@router.get("/invoices", response_model=Page[InvoiceOut], summary="List invoices")
def list_invoices(status: str | None = Query(None, max_length=16), client_id: str | None = Query(None, max_length=10),
                  page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    stmt = select(Invoice)
    if status:
        stmt = stmt.where(Invoice.status == status.upper())
    if client_id:
        stmt = stmt.where(Invoice.client_id == client_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(Invoice.invoice_id).limit(page_size).offset((page - 1) * page_size)).all()
    return Page[InvoiceOut](items=[invoice_out(db, i) for i in rows], total=total, page=page, page_size=page_size, pages=-(-total // page_size))


@router.get("/invoices/{invoice_id}", response_model=InvoiceOut, summary="One invoice with its lines")
def get_invoice(invoice_id: str, db: Session = Depends(get_db)):
    return invoice_out(db, svc.get_invoice(db, invoice_id))


@router.post("/invoices", response_model=InvoiceOut, status_code=201, summary="Create a DRAFT invoice (GST is added by the client's type)")
def create_invoice(body: InvoiceIn, caller: Caller = Depends(require_finance), db: Session = Depends(get_db)):
    inv = committed(db, lambda: svc.create_invoice(db, client_id=body.client_id, invoice_date=body.invoice_date, due_date=body.due_date,
                                                    po_number=body.po_number, created_by=who(caller), items=[i.model_dump() for i in body.items]))
    return invoice_out(db, inv)


@router.post("/invoices/mark-overdue", summary="Mark SENT and PARTIALLY_PAID invoices that are past their due date as OVERDUE")
def mark_overdue(as_of: date | None = Query(None, description="Default: today"), db: Session = Depends(get_db)):
    changed = committed(db, lambda: svc.mark_overdue(db, as_of or date.today()))
    return {"as_of": as_of or date.today(), "marked_overdue": changed}


@router.post("/invoices/{invoice_id}/send", response_model=InvoiceOut, summary="Send a DRAFT invoice: this posts it to the ledger")
def send_invoice(invoice_id: str, caller: Caller = Depends(require_finance), db: Session = Depends(get_db)):
    return invoice_out(db, committed(db, lambda: svc.send_invoice(db, invoice_id, who(caller))))


@router.post("/invoices/{invoice_id}/payments", response_model=PaymentOut, status_code=201, summary="Record a payment: bank is debited, receivable is credited")
def pay_invoice(invoice_id: str, body: PaymentIn, caller: Caller = Depends(require_finance), db: Session = Depends(get_db)):
    return committed(db, lambda: svc.record_payment(db, invoice_id, amount=body.amount, payment_date=body.payment_date, payment_mode=body.payment_mode,
                                                    reference_no=body.reference_no, received_by=who(caller)))


@router.post("/invoices/{invoice_id}/cancel", response_model=InvoiceOut, summary="Cancel an invoice (a posted one is reversed, never deleted)")
def cancel_invoice(invoice_id: str, body: CancelIn, caller: Caller = Depends(require_finance), db: Session = Depends(get_db)):
    inv = committed(db, lambda: svc.cancel_invoice(db, invoice_id, reason=body.reason, created_by=who(caller), cancel_date=body.cancel_date or date.today()))
    return invoice_out(db, inv)


@router.get("/receivables", response_model=list[ReceivableOut], summary="Who owes what")
def list_receivables(response: Response, as_of: date | None = Query(None, description="Used for 'overdue'. Default: today"),
                     p: PageParams = Depends(page_params), db: Session = Depends(get_db)):
    return paginate_list(svc.receivables(db, as_of), p, response)


@router.get("/receivables/reconciliation", response_model=ReconciliationOut, summary="Check 3: ledger receivable equals the open invoices")
def reconciliation(db: Session = Depends(get_db)):
    return svc.reconcile_receivables(db)


@router.get("/receivables/{client_id}", response_model=ReceivableOut, summary="What one client owes")
def client_receivable(client_id: str, as_of: date | None = Query(None), db: Session = Depends(get_db)):
    svc.get_client(db, client_id)
    rows = svc.receivables(db, as_of, client_id)
    if rows:
        return rows[0]
    return ReceivableOut(client_id=client_id, client_name=svc.get_client(db, client_id).client_name, open_invoices=0, balance_due=0, overdue_amount=0, invoices=[])
