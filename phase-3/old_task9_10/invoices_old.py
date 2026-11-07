"""Invoices and payments (Task 10 / LF-10). Every step that moves money is posted to the ledger.

Status flow:
    DRAFT --send--> SENT --payment--> PARTIALLY_PAID --payment--> PAID
                      |                   |
                      +---- past due date +--> OVERDUE  (still collects payments, ends PAID)
    DRAFT or SENT/OVERDUE with no money received --cancel--> CANCELLED

Posting rules (accounts from the chart of accounts):
    send     debit  1100 Accounts Receivable   total
             credit income account(s)          each line's amount
             credit 2200 GST Output Payable    GST (domestic clients 18%, export clients 0%)
    payment  debit  1001 Bank                  amount
             credit 1100 Accounts Receivable   amount
    cancel   a sent invoice is cancelled by REVERSING its entry (never by editing or deleting it)
DRAFT and CANCELLED invoices never post. Like the other services, these functions only flush.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..errors import BusinessRuleError, not_found
from ..models import ChartAccount, Client, Invoice, InvoiceItem, InvoicePayment
from . import ledger

RECEIVABLE, BANK, GST_OUTPUT = 1100, 1001, 2200
DRAFT, SENT, PARTIALLY_PAID, PAID, OVERDUE, CANCELLED = "DRAFT", "SENT", "PARTIALLY_PAID", "PAID", "OVERDUE", "CANCELLED"
OPEN = (SENT, PARTIALLY_PAID, OVERDUE)  # money still expected: these make up the receivables
GST_DOMESTIC, GST_EXPORT = Decimal("18.00"), Decimal("0.00")
TWO = Decimal("0.01")
RUPEE = Decimal("1")
PAYMENT_MODES = ("NEFT", "RTGS", "Wire Transfer", "UPI Business")


@dataclass
class ItemIn:
    description: str
    quantity: Decimal | int | str
    unit_price: Decimal | int | str
    revenue_account: int | None = None  # defaults to the client's main service line


# ---------------------------------------------------------------- pure rules
def round_money(value: Decimal) -> Decimal:
    """Invoice amounts are WHOLE RUPEES, half rounds up. Every one of the 1,542 lines, 743 subtotals, GST amounts and
    totals in the official data is a whole number of rupees, so that is the company's invoicing convention."""
    return value.quantize(RUPEE, rounding=ROUND_HALF_UP).quantize(TWO)


def gst_for(client_type: str, subtotal: Decimal) -> tuple[Decimal, Decimal]:
    """(rate, amount). Domestic clients pay 18% GST; export services are zero-rated."""
    rate = GST_DOMESTIC if client_type == "DOMESTIC" else GST_EXPORT
    return rate, round_money(subtotal * rate / 100)


def invoice_number(financial_year: str, sequence: int) -> str:
    return f"INV/{financial_year}/{sequence:04d}"


def status_after_payment(current: str, balance_due: Decimal) -> str:
    if balance_due == 0:
        return PAID
    return OVERDUE if current == OVERDUE else PARTIALLY_PAID


# ---------------------------------------------------------------- helpers
def _get(db: Session, invoice_id: str) -> Invoice:
    inv = db.get(Invoice, invoice_id)
    if inv is None:
        raise not_found("Invoice")
    return inv


def _next(db: Session, column, prefix: str) -> int:
    top = db.scalar(select(func.max(column)).where(column.like(f"{prefix}%")))
    return int(top[len(prefix):]) + 1 if top else 1


def _income_account(db: Session, code: int) -> ChartAccount:
    acc = db.get(ChartAccount, code)
    if acc is None or acc.account_type != "INCOME" or acc.is_group == "Y":
        raise BusinessRuleError(f"Account {code} is not an income account that can take revenue")
    return acc


def items_of(db: Session, invoice_id: str) -> list[InvoiceItem]:
    return list(db.scalars(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice_id).order_by(InvoiceItem.line_no)))


def payments_of(db: Session, invoice_id: str) -> list[InvoicePayment]:
    return list(db.scalars(select(InvoicePayment).where(InvoicePayment.invoice_id == invoice_id).order_by(InvoicePayment.payment_date, InvoicePayment.payment_id)))


# ---------------------------------------------------------------- write
def create_invoice(
    db: Session, client_id: str, invoice_date: date, items: list[ItemIn], created_by: str, po_number: str | None = None
) -> Invoice:
    """Create a DRAFT. It is not posted and no money is owed until it is sent."""
    client = db.get(Client, client_id)
    if client is None:
        raise not_found("Client")
    if client.is_active != "Y":
        raise BusinessRuleError(f"Client {client_id} is not active")
    if not items:
        raise BusinessRuleError("An invoice needs at least one line")
    if not created_by or not created_by.strip():
        raise BusinessRuleError("An invoice needs created_by")

    lines = []
    for n, it in enumerate(items, start=1):
        qty, price = ledger.money(it.quantity, f"Line {n} quantity"), ledger.money(it.unit_price, f"Line {n} unit price")
        if qty <= 0 or price <= 0:
            raise BusinessRuleError(f"Line {n}: quantity and unit price must be more than zero")
        if not it.description or not it.description.strip():
            raise BusinessRuleError(f"Line {n} needs a description")
        account = it.revenue_account or client.primary_service_line
        _income_account(db, account)
        lines.append((it.description.strip()[:100], qty, price, round_money(qty * price), account))

    subtotal = sum((amount for *_, amount, _ in lines), Decimal("0.00"))
    rate, gst = gst_for(client.client_type, subtotal)
    total = subtotal + gst

    fy = ledger.financial_year_of(invoice_date)
    in_year = db.scalar(select(func.count()).select_from(Invoice).where(Invoice.invoice_number.like(f"INV/{fy}/%")))
    inv = Invoice(
        invoice_id=f"INV-{_next(db, Invoice.invoice_id, 'INV-'):05d}",
        invoice_number=invoice_number(fy, in_year + 1),
        client_id=client_id,
        invoice_date=invoice_date,
        due_date=invoice_date + timedelta(days=client.payment_terms_days),
        service_line_account=lines[0][4],
        currency="INR",
        subtotal=subtotal, gst_rate_percent=rate, gst_amount=gst, total_amount=total,
        amount_paid=Decimal("0.00"), balance_due=total,
        status=DRAFT, last_payment_date=None, po_number=po_number,
        carried_in_from_prior_period="N", created_by=created_by.strip(),
        created_at=datetime.now().replace(microsecond=0), ledger_entry_id=None,
    )
    db.add(inv)
    db.flush()
    first = _next(db, InvoiceItem.invoice_item_id, "II-")
    for n, (desc, qty, price, amount, account) in enumerate(lines, start=1):
        db.add(InvoiceItem(invoice_item_id=f"II-{first + n - 1:06d}", invoice_id=inv.invoice_id, line_no=n,
                           description=desc, quantity=qty, unit_price=price, amount=amount, revenue_account=account))
    db.flush()
    return inv


def posting_lines(inv: Invoice, items: list[InvoiceItem]) -> list[ledger.LineIn]:
    """The ledger lines for sending an invoice: receivable debited, income and GST credited (wording as in the books)."""
    income: dict[int, Decimal] = defaultdict(lambda: Decimal("0.00"))
    for item in items:
        income[item.revenue_account] += item.amount
    lines = [ledger.LineIn(RECEIVABLE, debit=inv.total_amount, description=f"Receivable {inv.invoice_number}")]
    lines += [ledger.LineIn(account, credit=amount, description=f"Revenue {inv.invoice_number}") for account, amount in sorted(income.items())]
    if inv.gst_amount > 0:
        lines.append(ledger.LineIn(GST_OUTPUT, credit=inv.gst_amount, description=f"GST output {inv.invoice_number}"))
    return lines


def payment_lines(amount: Decimal, reference_no: str) -> list[ledger.LineIn]:
    """The ledger lines for money received: bank debited, receivable credited."""
    return [
        ledger.LineIn(BANK, debit=amount, description=f"Bank receipt {reference_no.strip()}"),
        ledger.LineIn(RECEIVABLE, credit=amount, description="Receivable cleared"),
    ]


def send_invoice(db: Session, invoice_id: str, created_by: str) -> Invoice:
    """DRAFT -> SENT, and post it: the client now owes us the total."""
    inv = _get(db, invoice_id)
    if inv.status != DRAFT:
        raise BusinessRuleError(f"Only a DRAFT invoice can be sent; {invoice_id} is {inv.status}", 409)
    client = db.get(Client, inv.client_id)
    entry = ledger.create_journal_entry(
        db, posting_lines(inv, items_of(db, invoice_id)), inv.invoice_date,
        f"Invoice {inv.invoice_number} - {client.client_name}", "INVOICE", inv.invoice_id, created_by,
    )
    inv.ledger_entry_id = entry.entry_id
    inv.status = SENT
    db.flush()
    return inv


def record_payment(
    db: Session, invoice_id: str, payment_date: date, amount, payment_mode: str, reference_no: str, received_by: str
) -> InvoicePayment:
    """Money received. Reduces the balance due and posts bank against receivable."""
    inv = _get(db, invoice_id)
    if inv.status in (DRAFT, CANCELLED):
        raise BusinessRuleError(f"{invoice_id} is {inv.status}; it cannot receive payments", 409)
    if inv.status == PAID:
        raise BusinessRuleError(f"{invoice_id} is already fully paid", 409)
    amount = ledger.money(amount, "Payment amount")
    if amount <= 0:
        raise BusinessRuleError("Payment amount must be more than zero")
    if amount > inv.balance_due:
        raise BusinessRuleError(f"Payment of {amount:,.2f} is more than the balance due of {inv.balance_due:,.2f}")
    if payment_date < inv.invoice_date:
        raise BusinessRuleError(f"A payment cannot be dated before the invoice ({inv.invoice_date})")
    if payment_mode not in PAYMENT_MODES:
        raise BusinessRuleError(f"payment_mode must be one of {', '.join(PAYMENT_MODES)}")
    if not reference_no or not reference_no.strip():
        raise BusinessRuleError("A payment needs a bank reference number")

    pay_id = f"PAY-{_next(db, InvoicePayment.payment_id, 'PAY-'):05d}"
    entry = ledger.create_journal_entry(
        db, payment_lines(amount, reference_no), payment_date, f"Receipt against {inv.invoice_number}", "INVOICE_PAYMENT", pay_id, received_by,
    )
    payment = InvoicePayment(
        payment_id=pay_id, invoice_id=invoice_id, payment_date=payment_date, amount=amount, payment_mode=payment_mode,
        reference_no=reference_no.strip(), received_by=received_by, ledger_entry_id=entry.entry_id,
    )
    db.add(payment)
    inv.amount_paid += amount
    inv.balance_due -= amount
    inv.last_payment_date = max(payment_date, inv.last_payment_date or payment_date)
    inv.status = status_after_payment(inv.status, inv.balance_due)
    db.flush()
    return payment


def cancel_invoice(db: Session, invoice_id: str, created_by: str, reason: str, entry_date: date | None = None) -> Invoice:
    """A draft is simply cancelled (nothing was posted). A sent invoice is cancelled by reversing its ledger entry."""
    inv = _get(db, invoice_id)
    if inv.status == CANCELLED:
        raise BusinessRuleError(f"{invoice_id} is already cancelled", 409)
    if inv.amount_paid > 0:
        raise BusinessRuleError(f"{invoice_id} has receipts of {inv.amount_paid:,.2f} and cannot be cancelled; issue a credit note instead", 409)
    if inv.ledger_entry_id is not None:  # it was posted, so the books must be corrected by a mirror-image entry
        ledger.reverse_journal_entry(db, inv.ledger_entry_id, created_by, f"{inv.invoice_number} cancelled: {reason}", entry_date)
    inv.status = CANCELLED
    inv.balance_due = Decimal("0.00")
    db.flush()
    return inv


def mark_overdue(db: Session, today: date) -> int:
    """Open invoices past their due date become OVERDUE. Returns how many changed."""
    late = db.scalars(select(Invoice).where(Invoice.status.in_([SENT, PARTIALLY_PAID]), Invoice.due_date < today, Invoice.balance_due > 0)).all()
    for inv in late:
        inv.status = OVERDUE
    db.flush()
    return len(late)


# ---------------------------------------------------------------- read
def receivables(db: Session) -> list[dict]:
    """Who owes what: open invoices added up per client, biggest debt first."""
    stmt = (
        select(
            Client.client_id, Client.client_name, func.count(Invoice.invoice_id), func.sum(Invoice.balance_due),
            func.min(Invoice.due_date),
        )
        .join(Invoice, Invoice.client_id == Client.client_id)
        .where(Invoice.status.in_(OPEN))
        .group_by(Client.client_id, Client.client_name)
    )
    rows = []
    for client_id, name, n, balance, oldest in db.execute(stmt):
        overdue = db.scalar(select(func.coalesce(func.sum(Invoice.balance_due), 0)).where(Invoice.client_id == client_id, Invoice.status == OVERDUE))
        rows.append({
            "client_id": client_id, "client_name": name, "open_invoices": n, "balance_due": Decimal(balance).quantize(TWO),
            "overdue_balance": Decimal(overdue).quantize(TWO), "oldest_due_date": oldest,
        })
    return sorted(rows, key=lambda r: (-r["balance_due"], r["client_id"]))


def client_open_invoices(db: Session, client_id: str) -> list[Invoice]:
    if db.get(Client, client_id) is None:
        raise not_found("Client")
    return list(db.scalars(select(Invoice).where(Invoice.client_id == client_id, Invoice.status.in_(OPEN)).order_by(Invoice.due_date, Invoice.invoice_id)))


def reconcile_receivables(db: Session) -> dict:
    """Check 3 in plain words: what the ledger says clients owe must equal the open invoices."""
    in_ledger = ledger.account_balance(db, RECEIVABLE)["balance"]
    open_total = Decimal(db.scalar(select(func.coalesce(func.sum(Invoice.balance_due), 0)).where(Invoice.status.in_(OPEN)))).quantize(TWO)
    return {"ledger_receivable": in_ledger, "open_invoices_total": open_total, "difference": in_ledger - open_total, "matches": in_ledger == open_total}
