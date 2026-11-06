"""Tasks 9 and 10 against the OFFICIAL ledger, invoices and payments (data/journal_*.csv, invoices.csv ...).

These tests do not blank the books: they read what the loader put in the database and check that my code agrees with it.
(The kit's own checker, verify_ledgerforge.py checks, is run on an export of this database too; see docs/evidence.)
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models import Client, Invoice, InvoiceItem, InvoicePayment, JournalEntry, JournalLine, PayrollRun
from app.services import invoices as inv_svc
from app.services.invoices import ItemIn, create_invoice, payment_lines, posting_lines, reconcile_receivables, receivables
from app.services.ledger import account_balance, trial_balance
from app.services.payroll_posting import build_lines, calculate_with_departments, reconcile_payroll

D = Decimal
HR = {"X-Role": "HR"}


def lines_of(db, entry_id):
    return list(db.scalars(select(JournalLine).where(JournalLine.entry_id == entry_id).order_by(JournalLine.line_no)))


def shape(lines, with_cost_centre=False):
    """Comparable form of journal lines: (account, debit, credit, description[, cost centre])."""
    out = []
    for l in lines:
        debit, credit = (l.debit, l.credit)
        desc = getattr(l, "line_description", None) if hasattr(l, "line_description") else l.description
        row = (l.account_code, D(debit), D(credit), desc)
        out.append(row + ((getattr(l, "cost_center_department_id", None),) if with_cost_centre else ()))
    return out


def mine_as_lines(line_ins):
    return [(l.account_code, D(l.debit), D(l.credit), l.description) for l in line_ins]


# ------------------------------------------------------------------ check 1: the official ledger
def test_the_official_ledger_is_loaded_and_balances(db):
    assert db.scalar(select(func.count()).select_from(JournalEntry)) == 2524
    assert db.scalar(select(func.count()).select_from(JournalLine)) == 6784
    per_entry: dict[str, list[Decimal]] = {}
    for entry_id, debit, credit in db.execute(select(JournalLine.entry_id, JournalLine.debit, JournalLine.credit)):
        totals = per_entry.setdefault(entry_id, [D(0), D(0)])
        totals[0] += debit
        totals[1] += credit
    assert len(per_entry) == 2524
    assert all(d == c for d, c in per_entry.values())  # check 1: no unbalanced entry (exact Decimal sums)
    assert sum(d for d, _ in per_entry.values()) == sum(c for _, c in per_entry.values())
    heads = {e.entry_id: e for e in db.scalars(select(JournalEntry))}
    assert all(heads[i].total_debit == heads[i].total_credit == d for i, (d, _) in per_entry.items())  # the stored totals agree too
    tb = trial_balance(db)
    assert tb["balanced"] and tb["equation"]["holds"]


def test_the_official_reversal_is_the_mirror_image_my_reversal_would_make(db):
    original = lines_of(db, "JE-001682")  # provision for statutory audit fee (MJ-0001)
    reversal = lines_of(db, "JE-001697")  # its reversal
    swapped = [(l.account_code, l.credit, l.debit, l.cost_center_department_id) for l in original]
    assert sorted(swapped, key=str) == sorted([(l.account_code, l.debit, l.credit, l.cost_center_department_id) for l in reversal], key=str)
    head = db.get(JournalEntry, "JE-001697")
    assert head.reversal_of_source_id == db.get(JournalEntry, "JE-001682").source_id == "MJ-0001"


# ------------------------------------------------------------------ check 2: payroll equals ledger
def test_check_2_payroll_equals_the_official_ledger_every_month(db):
    rec = reconcile_payroll(db)
    assert rec["posted"] == 18 and rec["not_posted"] == 0 and rec["all_match"] and rec["largest_difference"] == 0


@pytest.mark.parametrize("run_id", [f"PR-2025-{m:02d}" for m in range(4, 13)] + [f"PR-2026-{m:02d}" for m in range(1, 10)])
def test_my_payroll_posting_is_the_official_entry_line_for_line(db, run_id):
    """The engine, the departments and the account layout give exactly the official entry: same lines, same order, same words."""
    run = db.get(PayrollRun, run_id)
    official = db.get(JournalEntry, run.journal_entry_id)
    mine = build_lines(db, calculate_with_departments(db, run))
    assert [(l.account_code, D(l.debit), D(l.credit), l.cost_center_department_id, l.description) for l in mine] == [
        (l.account_code, l.debit, l.credit, l.cost_center_department_id, l.line_description) for l in lines_of(db, official.entry_id)
    ]
    assert official.description == f"Payroll posting {run_id}" and official.entry_date == run.period_end
    assert official.created_by == run.run_by and official.source_type == "PAYROLL_RUN" and official.source_id == run_id


# ------------------------------------------------------------------ check 3 and the invoices
def test_check_3_receivables_equal_open_invoices_on_the_official_books(db):
    check = reconcile_receivables(db)
    assert check["matches"] and check["difference"] == 0
    assert check["ledger_receivable"] == check["open_invoices_total"] == D("139394278.00")  # the figure the kit's checker prints


def test_the_receivables_list_adds_up_to_the_ledger(db):
    rows = receivables(db)
    assert len(rows) > 0 and sum(r["balance_due"] for r in rows) == D("139394278.00")
    assert rows == sorted(rows, key=lambda r: (-r["balance_due"], r["client_id"]))
    assert sum(r["overdue_balance"] for r in rows) == db.scalar(select(func.sum(Invoice.balance_due)).where(Invoice.status == "OVERDUE"))


def test_every_official_invoice_is_internally_consistent(db):
    paid = dict(db.execute(select(InvoicePayment.invoice_id, func.sum(InvoicePayment.amount)).group_by(InvoicePayment.invoice_id)).all())
    problems = []
    for inv in db.scalars(select(Invoice)):
        owed = D(0) if inv.status == "CANCELLED" else inv.total_amount - inv.amount_paid  # a cancelled invoice owes nothing
        if inv.balance_due != owed:
            problems.append((inv.invoice_id, "balance"))
        if D(paid.get(inv.invoice_id, 0)) != inv.amount_paid:
            problems.append((inv.invoice_id, "paid"))
        if inv.total_amount != inv.subtotal + inv.gst_amount:
            problems.append((inv.invoice_id, "total"))
        if inv.status == "PAID" and inv.balance_due != 0:
            problems.append((inv.invoice_id, "paid but owing"))
        if inv.status in ("DRAFT", "CANCELLED") and inv.ledger_entry_id is not None:
            problems.append((inv.invoice_id, "posted although not sent"))
    assert problems == []


def test_my_invoice_posting_is_the_official_entry_for_every_posted_invoice(db):
    clients = {c.client_id: c for c in db.scalars(select(Client))}
    checked = 0
    for entry in db.scalars(select(JournalEntry).where(JournalEntry.source_type == "INVOICE")):
        inv = db.get(Invoice, entry.source_id)
        mine = posting_lines(inv, inv_svc.items_of(db, inv.invoice_id))
        assert sorted(mine_as_lines(mine)) == sorted(shape(lines_of(db, entry.entry_id))), inv.invoice_id
        assert entry.description == f"Invoice {inv.invoice_number} - {clients[inv.client_id].client_name}" and entry.entry_date == inv.invoice_date
        assert inv.ledger_entry_id == entry.entry_id and entry.created_by == inv.created_by
        checked += 1
    assert checked == 687


def test_my_payment_posting_is_the_official_entry_for_every_receipt(db):
    checked = 0
    for entry in db.scalars(select(JournalEntry).where(JournalEntry.source_type == "INVOICE_PAYMENT")):
        pay = db.get(InvoicePayment, entry.source_id)
        inv = db.get(Invoice, pay.invoice_id)
        assert mine_as_lines(payment_lines(pay.amount, pay.reference_no)) == shape(lines_of(db, entry.entry_id)), pay.payment_id
        assert entry.description == f"Receipt against {inv.invoice_number}" and entry.entry_date == pay.payment_date
        assert pay.ledger_entry_id == entry.entry_id
        checked += 1
    assert checked == 709


def test_my_invoice_arithmetic_agrees_with_all_743_official_invoices(db):
    """Replay every official invoice through create_invoice (then roll back): GST, totals, due dates and numbers must agree."""
    by_fy: dict[str, list[Invoice]] = {}
    for inv in db.scalars(select(Invoice).order_by(Invoice.invoice_id)):
        by_fy.setdefault(inv.invoice_number.split("/")[1], []).append(inv)
    off_by_one = lines = 0
    for fy, invoices in by_fy.items():
        for sequence, inv in enumerate(invoices, start=1):
            assert inv.invoice_number == inv_svc.invoice_number(fy, sequence)  # numbers count 1..n in each financial year
    for inv in db.scalars(select(Invoice)):
        items = inv_svc.items_of(db, inv.invoice_id)
        draft = create_invoice(
            db, inv.client_id, inv.invoice_date, [ItemIn(i.description, i.quantity, i.unit_price, i.revenue_account) for i in items], "U-0099"
        )
        assert draft.gst_rate_percent == inv.gst_rate_percent and draft.due_date == inv.due_date, inv.invoice_id
        # the GST rule: GST = subtotal x rate, to the whole rupee; the total is subtotal + GST
        assert inv_svc.gst_for("EXPORT" if inv.gst_rate_percent == 0 else "DOMESTIC", inv.subtotal)[1] == inv.gst_amount, inv.invoice_id
        assert inv.total_amount == inv.subtotal + inv.gst_amount
        mine = {l.line_no: l.amount for l in inv_svc.items_of(db, draft.invoice_id)}
        for item in items:  # the official unit price is derived from the amount, so a line can differ by at most 1 rupee
            lines += 1
            gap = abs(mine[item.line_no] - item.amount)
            assert gap <= 1, (inv.invoice_id, item.line_no)
            off_by_one += gap == 1
        db.rollback()
    assert lines == 1542 and off_by_one / lines < 0.10  # 91% of lines agree to the rupee, the rest by a rupee


# ------------------------------------------------------------------ the API on the official books
def test_api_on_the_official_books(client):
    headers = {"X-Role": "ACCOUNTANT"}

    tb = client.get("/ledger/trial-balance", headers=headers).json()
    assert tb["balanced"] and tb["equation"]["holds"]

    assert client.get(
        "/receivables/reconciliation", headers=headers
    ).json() == {
        "ledger_receivable_1100": "139394278.00",
        "open_invoices_balance_due": "139394278.00",
        "difference": "0.00",
        "matches": True,
        "open_invoice_count": 62,
    }
    rec = client.get("/payroll/ledger-reconciliation", headers=HR).json()
    assert rec["posted"] == 18 and rec["all_match"] and Decimal(str(rec["largest_difference"])) == 0
    entry = client.get("/journal-entries/JE-000105").json()
    assert entry["source_id"] == "PR-2025-04" and len(entry["lines"]) == 43
    assert client.get("/invoices", params={"status": "PARTIALLY_PAID"}).json()["total"] == 1
    assert client.post("/payroll/runs/PR-2025-04/post", json={"created_by": "U-0099"}, headers=HR).status_code == 409  # already in the books


def test_balance_of_receivable_on_a_date_in_the_official_books(db):
    first = account_balance(db, 1100, date(2025, 4, 1))["balance"]  # after the opening balances
    last = account_balance(db, 1100)["balance"]
    assert first > 0 and last == D("139394278.00")
