"""A small business story run through YOUR ledger (Tasks 9 and 10), printed as tables.

    python -m scripts.demo_books

It creates real entries in your database, so afterwards `python -m scripts.export_tables` and the course checker run on
data that includes entries made by your own code (manual entry, reversal, invoices, payments, a cancellation).
Run it on a database you can rebuild (`python -m scripts.seed` resets everything).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.database import SessionLocal
from app.models import Invoice, JournalEntry
from app.services import invoicing, ledger

ZERO = Decimal("0.00")
WHO = "DEMO"


def run_demo(db) -> dict:
    out: dict = {}
    # 1) a manual entry, then the correction the only allowed way: a reversal
    manual = ledger.create_journal_entry(
        db, entry_date=date(2026, 10, 5), description="Cash sale (entered twice by mistake)", created_by=WHO,
        lines=[ledger.Line("1001", debit=Decimal("5000.00"), description="Cash received"), ledger.Line("4001", credit=Decimal("5000.00"), description="Sale")],
    )
    reversal = ledger.reverse_entry(db, manual.entry_id, entry_date=date(2026, 10, 6), created_by=WHO, reason="Entered twice by mistake")
    out["manual"], out["reversal"] = manual.entry_id, reversal.entry_id

    def item(price: str):
        return {"description": "Consulting", "quantity": 10, "unit_price": price, "revenue_account": "4001"}

    # 2) invoice A: draft -> sent -> two payments -> paid
    a = invoicing.create_invoice(db, client_id="CL-002", invoice_date=date(2026, 10, 5), items=[item("1000.00")], created_by=WHO)
    out["draft_never_posted"] = a.ledger_entry_id is None
    invoicing.send_invoice(db, a.invoice_id, WHO)
    invoicing.record_payment(db, a.invoice_id, amount=Decimal("4000.00"), payment_date=date(2026, 10, 20), payment_mode="Bank Transfer", reference_no="DEMO-UTR-1", received_by=WHO)
    out["after_part_payment"] = a.status
    invoicing.record_payment(db, a.invoice_id, amount=Decimal("7800.00"), payment_date=date(2026, 10, 25), payment_mode="Bank Transfer", reference_no="DEMO-UTR-2", received_by=WHO)
    out["invoice_a"] = (a.invoice_id, a.status)

    # 3) invoice B: sent, then cancelled (reversal, nothing deleted)
    b = invoicing.create_invoice(db, client_id="CL-021", invoice_date=date(2026, 10, 7), items=[item("2000.00")], created_by=WHO)
    invoicing.send_invoice(db, b.invoice_id, WHO)
    invoicing.cancel_invoice(db, b.invoice_id, reason="Wrong client", created_by=WHO, cancel_date=date(2026, 10, 8))
    out["invoice_b"] = (b.invoice_id, b.status)

    # 4) invoice C: left as a draft (a draft never posts)
    c = invoicing.create_invoice(db, client_id="CL-002", invoice_date=date(2026, 10, 9), items=[item("500.00")], created_by=WHO)
    out["invoice_c"] = (c.invoice_id, c.status, c.ledger_entry_id)
    db.flush()

    out["reconciliation"] = invoicing.reconcile_receivables(db)
    tb = ledger.trial_balance(db)
    out["trial_balance"] = {k: tb[k] for k in ("total_debit", "total_credit", "balanced", "equation_holds")}
    return out


def show(db, result: dict) -> None:
    print("Entries made by this demo (created_by = DEMO)\n")
    print(f"{'entry':<11}{'date':<12}{'type':<17}{'debit total':>14}  description")
    for e in db.scalars(select(JournalEntry).where(JournalEntry.created_by == WHO).order_by(JournalEntry.entry_id)):
        print(f"{e.entry_id:<11}{e.entry_date.isoformat():<12}{e.source_type:<17}{e.total_debit:>14,.2f}  {e.description[:70]}")
    print("\nInvoices")
    for iid in (result["invoice_a"][0], result["invoice_b"][0], result["invoice_c"][0]):
        inv = db.get(Invoice, iid)
        print(f"  {inv.invoice_id} {inv.invoice_number} total {inv.total_amount:>10,.2f} paid {inv.amount_paid:>10,.2f} balance {inv.balance_due:>10,.2f}  {inv.status:<10} ledger entry: {inv.ledger_entry_id}")
    r = result["reconciliation"]
    print(f"\nCheck 3: ledger 1100 = {r['ledger_receivable_1100']:,.2f}; open invoices = {r['open_invoices_balance_due']:,.2f}; match: {r['matches']}")
    t = result["trial_balance"]
    print(f"Trial balance: debits {t['total_debit']:,.2f} = credits {t['total_credit']:,.2f}: {t['balanced']}; accounting equation holds: {t['equation_holds']}")


def main() -> None:
    with SessionLocal() as db:
        result = run_demo(db)
        db.commit()
        show(db, result)


if __name__ == "__main__":
    main()
