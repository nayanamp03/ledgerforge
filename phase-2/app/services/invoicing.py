"""Clients, invoices and payments, posted to the ledger (Task 10 / LF-10).

Status flow
    DRAFT --send--> SENT --payment--> PARTIALLY_PAID --payment--> PAID
                     |                      |
                     +---- past due date ---+--> OVERDUE (still collectable; a payment moves it to PARTIALLY_PAID or PAID)
    DRAFT --cancel--> CANCELLED (never posted, so the ledger is untouched)
    SENT/OVERDUE with NO payment --cancel--> CANCELLED, by REVERSING the invoice entry (history stays; nothing is deleted)
    PAID, or any invoice that has a payment --> cannot be cancelled here (it would need a credit note or a refund)

Posting rules (same as the official data)
    send an invoice :  Debit 1100 Accounts Receivable (total)   Credit income account (subtotal)   Credit 2200 GST Output (GST amount, if any)
    receive payment :  Debit 1001 Bank (amount)                 Credit 1100 Accounts Receivable (amount)
    DRAFT and CANCELLED invoices never post. GST: 18% for DOMESTIC clients, 0% for EXPORT clients.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..errors import BusinessRuleError, not_found
from ..models import Account, Client, Invoice, InvoiceItem, InvoicePayment, JournalEntry
from .ledger import Line, account_balance, create_journal_entry, financial_year_label, reverse_entry

ZERO = Decimal("0.00")
BANK, RECEIVABLE, GST_OUTPUT = "1001", "1100", "2200"
OPEN_STATUSES = ("SENT", "PARTIALLY_PAID", "OVERDUE")
DOMESTIC_GST_PERCENT = Decimal("18")


def money(x: Decimal) -> Decimal:
    return Decimal(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _next(db: Session, column, prefix: str) -> int:
    top = db.scalar(select(func.max(column)))
    return int(top.split("-")[1]) + 1 if top else 1


def get_invoice(db: Session, invoice_id: str) -> Invoice:
    inv = db.get(Invoice, invoice_id)
    if inv is None:
        raise not_found(f"Invoice {invoice_id}")
    return inv


def get_client(db: Session, client_id: str) -> Client:
    c = db.get(Client, client_id)
    if c is None:
        raise not_found(f"Client {client_id}")
    return c


def invoice_items(db: Session, invoice_id: str) -> list[InvoiceItem]:
    return list(db.scalars(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice_id).order_by(InvoiceItem.line_no)))


# ------------------------------------------------------------------ create (DRAFT)
def create_invoice(db: Session, *, client_id: str, invoice_date: date, items: list[dict], due_date: date | None = None,
                   po_number: str | None = None, created_by: str | None = None) -> Invoice:
    client = get_client(db, client_id)
    if client.is_active != "Y":
        raise BusinessRuleError(f"Client {client_id} is not active")
    if not items:
        raise BusinessRuleError("An invoice needs at least one line")
    income = {a.account_code for a in db.scalars(select(Account).where(Account.account_type == "INCOME", Account.is_group == "N", Account.is_active == "Y"))}

    rows, subtotal = [], ZERO
    for n, it in enumerate(items, start=1):
        if it["revenue_account"] not in income:
            raise BusinessRuleError(f"Line {n}: {it['revenue_account']} is not an income account")
        qty, price = Decimal(str(it["quantity"])), Decimal(str(it["unit_price"]))
        if qty <= 0 or price <= 0:
            raise BusinessRuleError(f"Line {n}: quantity and unit price must be above zero")
        amount = money(qty * price)
        subtotal += amount
        rows.append((n, it["description"], qty, price, amount, it["revenue_account"]))

    rate = DOMESTIC_GST_PERCENT if client.client_type == "DOMESTIC" else ZERO
    gst = money(subtotal * rate / 100)
    due = due_date or invoice_date + timedelta(days=client.payment_terms_days)
    if due < invoice_date:
        raise BusinessRuleError("The due date cannot be before the invoice date")
    fy = financial_year_label(invoice_date)
    prefix = f"INV/{fy}/"
    numbers = [int(x.rsplit("/", 1)[1]) for x in db.scalars(select(Invoice.invoice_number).where(Invoice.invoice_number.like(prefix + "%")))]

    inv = Invoice(
        invoice_id=f"INV-{_next(db, Invoice.invoice_id, 'INV'):05d}", invoice_number=f"{prefix}{max(numbers, default=0) + 1:04d}",
        client_id=client_id, invoice_date=invoice_date, due_date=due, service_line_account=rows[0][5], currency="INR" if client.client_type == "DOMESTIC" else "USD",
        subtotal=subtotal, gst_rate_percent=rate, gst_amount=gst, total_amount=subtotal + gst, amount_paid=ZERO, balance_due=subtotal + gst,
        status="DRAFT", po_number=po_number, carried_in_from_prior_period="N", created_by=created_by,
        created_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"), ledger_entry_id=None,
    )
    db.add(inv)
    db.flush()
    first = _next(db, InvoiceItem.invoice_item_id, "II")
    for i, (n, desc, qty, price, amount, acct) in enumerate(rows):
        db.add(InvoiceItem(invoice_item_id=f"II-{first + i:06d}", invoice_id=inv.invoice_id, line_no=n, description=desc, quantity=qty,
                           unit_price=price, amount=amount, revenue_account=acct))
    db.flush()
    return inv


# ------------------------------------------------------------------ posting
def build_invoice_lines(db: Session, inv: Invoice) -> list[Line]:
    revenue: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for it in invoice_items(db, inv.invoice_id):
        revenue[it.revenue_account] += it.amount
    lines = [Line(RECEIVABLE, debit=inv.total_amount, description=f"Receivable {inv.invoice_number}")]
    lines += [Line(acct, credit=amount, description=f"Revenue {inv.invoice_number}") for acct, amount in sorted(revenue.items())]
    if inv.gst_amount > 0:
        lines.append(Line(GST_OUTPUT, credit=inv.gst_amount, description=f"GST output {inv.invoice_number}"))
    return lines


def send_invoice(db: Session, invoice_id: str, created_by: str | None, today: date | None = None) -> Invoice:
    inv = get_invoice(db, invoice_id)
    if inv.status != "DRAFT":
        raise BusinessRuleError(f"Only a DRAFT invoice can be sent (this one is {inv.status})", 409)
    client = get_client(db, inv.client_id)
    entry = create_journal_entry(
        db, entry_date=inv.invoice_date, description=f"Invoice {inv.invoice_number} - {client.client_name}", lines=build_invoice_lines(db, inv),
        source_type="INVOICE", source_id=inv.invoice_id, created_by=created_by,
    )
    inv.ledger_entry_id = entry.entry_id
    inv.status = "SENT"
    return inv


def record_payment(db: Session, invoice_id: str, *, amount: Decimal, payment_date: date, payment_mode: str, reference_no: str | None,
                   received_by: str | None) -> InvoicePayment:
    inv = get_invoice(db, invoice_id)
    if inv.status not in OPEN_STATUSES:
        raise BusinessRuleError(f"A payment can only be recorded against a SENT, PARTIALLY_PAID or OVERDUE invoice (this one is {inv.status})", 409)
    amount = money(Decimal(str(amount)))
    if amount <= 0:
        raise BusinessRuleError("The payment must be more than zero")
    if amount > inv.balance_due:
        raise BusinessRuleError(f"The payment {amount:,.2f} is more than the balance due {inv.balance_due:,.2f}")
    if payment_date < inv.invoice_date:
        raise BusinessRuleError("A payment cannot be dated before the invoice")

    pid = f"PAY-{_next(db, InvoicePayment.payment_id, 'PAY'):05d}"
    entry = create_journal_entry(
        db, entry_date=payment_date, description=f"Receipt against {inv.invoice_number}",
        lines=[Line(BANK, debit=amount, description=f"Bank receipt {reference_no or pid}"), Line(RECEIVABLE, credit=amount, description="Receivable cleared")],
        source_type="INVOICE_PAYMENT", source_id=pid, created_by=received_by,
    )
    pay = InvoicePayment(payment_id=pid, invoice_id=inv.invoice_id, payment_date=payment_date, amount=amount, payment_mode=payment_mode,
                         reference_no=reference_no, received_by=received_by, ledger_entry_id=entry.entry_id)
    db.add(pay)
    inv.amount_paid = inv.amount_paid + amount
    inv.balance_due = inv.total_amount - inv.amount_paid
    inv.last_payment_date = payment_date if inv.last_payment_date is None else max(inv.last_payment_date, payment_date)
    if inv.balance_due == 0:
        inv.status = "PAID"
    elif inv.status == "SENT":
        inv.status = "PARTIALLY_PAID"  # an OVERDUE invoice stays OVERDUE until it is paid in full
    db.flush()
    return pay


def cancel_invoice(db: Session, invoice_id: str, *, reason: str, created_by: str | None, cancel_date: date) -> Invoice:
    inv = get_invoice(db, invoice_id)
    if inv.status == "CANCELLED":
        raise BusinessRuleError("This invoice is already cancelled", 409)
    if inv.status == "DRAFT":
        inv.status = "CANCELLED"  # never posted: the ledger is untouched
        return inv
    if inv.amount_paid > 0 or inv.status in ("PAID", "PARTIALLY_PAID"):
        raise BusinessRuleError("An invoice that has received a payment cannot be cancelled here; it needs a credit note or a refund", 409)
    if inv.ledger_entry_id is None:
        raise BusinessRuleError("This invoice is part of the opening balance and has no entry of its own to reverse", 409)
    reverse_entry(db, inv.ledger_entry_id, entry_date=max(cancel_date, inv.invoice_date), created_by=created_by, reason=f"Invoice cancelled: {reason}")
    inv.status = "CANCELLED"
    inv.balance_due = ZERO  # nothing is owed any more
    return inv


def mark_overdue(db: Session, as_of: date) -> int:
    """SENT or PARTIALLY_PAID invoices whose due date has passed become OVERDUE. Returns how many changed."""
    late = db.scalars(select(Invoice).where(Invoice.status.in_(("SENT", "PARTIALLY_PAID")), Invoice.due_date < as_of)).all()
    for inv in late:
        inv.status = "OVERDUE"
    return len(late)


# ------------------------------------------------------------------ receivables
def receivables(db: Session, as_of: date | None = None, client_id: str | None = None) -> list[dict]:
    """Who owes what: open invoices grouped by client. 'Overdue' means the due date is before `as_of` (default: today)."""
    as_of = as_of or date.today()
    stmt = select(Invoice, Client).join(Client, Client.client_id == Invoice.client_id).where(Invoice.status.in_(OPEN_STATUSES), Invoice.balance_due > 0)
    if client_id:
        stmt = stmt.where(Invoice.client_id == client_id)
    groups: dict[str, dict] = {}
    for inv, client in db.execute(stmt.order_by(Invoice.due_date)):
        g = groups.setdefault(client.client_id, {"client_id": client.client_id, "client_name": client.client_name, "open_invoices": 0,
                                                 "balance_due": ZERO, "overdue_amount": ZERO, "oldest_due_date": None, "invoices": []})
        g["open_invoices"] += 1
        g["balance_due"] += inv.balance_due
        if inv.due_date < as_of:
            g["overdue_amount"] += inv.balance_due
        g["oldest_due_date"] = g["oldest_due_date"] or inv.due_date
        g["invoices"].append({"invoice_id": inv.invoice_id, "invoice_number": inv.invoice_number, "due_date": inv.due_date, "status": inv.status,
                              "total_amount": inv.total_amount, "amount_paid": inv.amount_paid, "balance_due": inv.balance_due})
    return sorted(groups.values(), key=lambda g: g["balance_due"], reverse=True)


def reconcile_receivables(db: Session) -> dict:
    """Check 3: the ledger's Accounts Receivable (1100) must equal the balance due on the open invoices."""
    ledger = account_balance(db, RECEIVABLE)["balance"]
    open_total = db.scalar(select(func.coalesce(func.sum(Invoice.balance_due), 0)).where(Invoice.status.in_(OPEN_STATUSES))) or 0
    open_total = Decimal(str(open_total)).quantize(Decimal("0.01"))
    return {"ledger_receivable_1100": ledger, "open_invoices_balance_due": open_total, "difference": ledger - open_total, "matches": ledger == open_total,
            "open_invoice_count": db.scalar(select(func.count()).select_from(Invoice).where(Invoice.status.in_(OPEN_STATUSES)))}
