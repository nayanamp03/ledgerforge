"""Task 10: invoices, payments and receivables. Every step that moves money must land correctly in the ledger."""
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.errors import BusinessRuleError
from app.models import Client, Invoice, JournalEntry, JournalLine
from app.services.invoices import (
    CANCELLED, DRAFT, OVERDUE, PAID, PARTIALLY_PAID, SENT, ItemIn, cancel_invoice, client_open_invoices, create_invoice, gst_for,
    invoice_number, mark_overdue, receivables, reconcile_receivables, record_payment, round_money, send_invoice, status_after_payment,
)
from app.services.ledger import account_balance


pytestmark = pytest.mark.usefixtures("blank_books")  # these tests start from blank books

D = Decimal
DAY = date(2026, 4, 1)
RECEIVABLE, BANK, GST = 1100, 1001, 2200


def client_of(db, kind, skip=0):
    return db.scalars(select(Client).where(Client.client_type == kind, Client.is_active == "Y").order_by(Client.client_id)).all()[skip]


def make(db, client=None, price="1583500", qty="1", day=DAY, **kw):
    client = client or client_of(db, "DOMESTIC")
    return create_invoice(db, client.client_id, day, [ItemIn("Annual maintenance contract", qty, price)], "U-0097", **kw)


def sent(db, **kw):
    inv = make(db, **kw)
    return send_invoice(db, inv.invoice_id, "U-0097")


def pay(db, inv, amount, day=date(2026, 4, 20), ref="UTR1"):
    return record_payment(db, inv.invoice_id, day, amount, "NEFT", ref, "U-0097")


def bal(db, code):
    return account_balance(db, code)["balance"]


def entries(db):
    return db.scalar(select(func.count()).select_from(JournalEntry))


# ------------------------------------------------------------------ the pure rules
def test_gst_is_18_percent_for_domestic_and_zero_for_export():
    assert gst_for("DOMESTIC", D("1583500.00")) == (D("18.00"), D("285030.00"))  # the example invoice in the data dictionary
    assert gst_for("EXPORT", D("1583500.00")) == (D("0.00"), D("0.00"))


def test_invoice_amounts_round_half_up_to_the_whole_rupee():
    """Every official line, subtotal, GST and total is a whole number of rupees."""
    assert round_money(D("0.5")) == D("1.00") and round_money(D("0.49")) == D("0.00") and round_money(D("2.5")) == D("3.00")
    assert round_money(D("234738.03")) == D("234738.00") and round_money(D("1304100.16")) == D("1304100.00")


def test_invoice_numbers_and_status_after_payment():
    assert invoice_number("2025-26", 7) == "INV/2025-26/0007"
    assert status_after_payment(SENT, D("10")) == PARTIALLY_PAID and status_after_payment(SENT, D("0")) == PAID
    assert status_after_payment(OVERDUE, D("10")) == OVERDUE and status_after_payment(OVERDUE, D("0")) == PAID


# ------------------------------------------------------------------ creating a draft
def test_a_draft_has_the_right_totals_and_is_not_posted(db):
    inv = make(db)
    assert (inv.status, inv.ledger_entry_id) == (DRAFT, None)
    assert (inv.subtotal, inv.gst_rate_percent, inv.gst_amount, inv.total_amount) == (D("1583500.00"), D("18.00"), D("285030.00"), D("1868530.00"))
    assert (inv.amount_paid, inv.balance_due, inv.currency, inv.carried_in_from_prior_period) == (D("0.00"), D("1868530.00"), "INR", "N")
    assert inv.invoice_id == "INV-00001" and inv.invoice_number == "INV/2026-27/0001"
    assert entries(db) == 0 and bal(db, RECEIVABLE) == 0  # DRAFT never posts


def test_due_date_follows_the_clients_payment_terms(db):
    c = client_of(db, "DOMESTIC")
    assert make(db, c).due_date == date(2026, 4, 1).fromordinal(date(2026, 4, 1).toordinal() + c.payment_terms_days)


def test_export_clients_pay_no_gst(db):
    inv = make(db, client_of(db, "EXPORT"))
    assert (inv.gst_rate_percent, inv.gst_amount, inv.total_amount) == (D("0.00"), D("0.00"), inv.subtotal)


def test_lines_add_up_and_default_to_the_clients_service_line(db):
    c = client_of(db, "DOMESTIC")
    inv = create_invoice(db, c.client_id, DAY, [ItemIn("Hours", "10.5", "2000.25"), ItemIn("Setup", 1, 500)], "U-0097")
    items = db.execute(select(Invoice.subtotal)).scalar_one()
    assert items == D("21503.00")  # 10.5 x 2000.25 = 21002.625 -> 21003 (whole rupee, half up), plus 500
    from app.services.invoices import items_of
    lines = items_of(db, inv.invoice_id)
    assert [(l.line_no, l.amount, l.revenue_account) for l in lines] == [(1, D("21003.00"), c.primary_service_line), (2, D("500.00"), c.primary_service_line)]
    assert inv.service_line_account == c.primary_service_line


def test_numbers_restart_each_financial_year(db):
    assert make(db, day=date(2026, 3, 31)).invoice_number == "INV/2025-26/0001"
    assert make(db, day=date(2026, 4, 1)).invoice_number == "INV/2026-27/0001"
    assert make(db, day=date(2026, 4, 2)).invoice_number == "INV/2026-27/0002"


@pytest.mark.parametrize(
    "items, fragment",
    [
        ([], "at least one line"),
        ([ItemIn("x", 0, 100)], "more than zero"),
        ([ItemIn("x", 1, -5)], "more than zero"),
        ([ItemIn("  ", 1, 100)], "needs a description"),
        ([ItemIn("x", 1, 100, revenue_account=5001)], "not an income account"),  # an expense
        ([ItemIn("x", 1, 100, revenue_account=4000)], "not an income account"),  # a heading
        ([ItemIn("x", 1, "10.005")], "more than 2 decimal places"),
    ],
)
def test_bad_invoices_are_refused(db, items, fragment):
    with pytest.raises(BusinessRuleError, match=fragment):
        create_invoice(db, client_of(db, "DOMESTIC").client_id, DAY, items, "U-0097")
    assert db.scalar(select(func.count()).select_from(Invoice)) == 0


def test_unknown_or_inactive_client_is_refused(db):
    with pytest.raises(BusinessRuleError) as err:
        create_invoice(db, "CL-999", DAY, [ItemIn("x", 1, 100)], "U-0097")
    assert err.value.status_code == 404
    c = client_of(db, "DOMESTIC")
    c.is_active = "N"
    db.flush()
    with pytest.raises(BusinessRuleError, match="not active"):
        make(db, c)


# ------------------------------------------------------------------ sending posts to the ledger
def test_sending_debits_receivable_and_credits_income_and_gst(db):
    c = client_of(db, "DOMESTIC")
    inv = sent(db, client=c)
    assert inv.status == SENT and inv.ledger_entry_id == "JE-000001"
    entry = db.get(JournalEntry, inv.ledger_entry_id)
    assert (entry.source_type, entry.source_id, entry.entry_date) == ("INVOICE", inv.invoice_id, DAY)
    assert entry.total_debit == entry.total_credit == D("1868530.00")
    rows = {(l.account_code, l.debit, l.credit) for l in db.scalars(select(JournalLine).where(JournalLine.entry_id == entry.entry_id))}
    assert rows == {(RECEIVABLE, D("1868530.00"), D("0")), (c.primary_service_line, D("0"), D("1583500.00")), (GST, D("0"), D("285030.00"))}
    assert bal(db, RECEIVABLE) == D("1868530.00") and bal(db, GST) == D("285030.00") and bal(db, c.primary_service_line) == D("1583500.00")


def test_an_export_invoice_posts_no_gst_line(db):
    inv = sent(db, client=client_of(db, "EXPORT"))
    lines = list(db.scalars(select(JournalLine).where(JournalLine.entry_id == inv.ledger_entry_id)))
    assert len(lines) == 2 and GST not in {l.account_code for l in lines} and bal(db, GST) == 0


def test_lines_on_different_income_accounts_are_credited_separately(db):
    c = client_of(db, "DOMESTIC")
    inv = create_invoice(db, c.client_id, DAY, [ItemIn("Build", 1, 1000, 4001), ItemIn("Support", 1, 500, 4004)], "U-0097")
    send_invoice(db, inv.invoice_id, "U-0097")
    assert (bal(db, 4001), bal(db, 4004), bal(db, GST), bal(db, RECEIVABLE)) == (D("1000.00"), D("500.00"), D("270.00"), D("1770.00"))


def test_an_invoice_can_only_be_sent_once(db):
    inv = sent(db)
    with pytest.raises(BusinessRuleError) as err:
        send_invoice(db, inv.invoice_id, "U-0097")
    assert err.value.status_code == 409 and entries(db) == 1
    with pytest.raises(BusinessRuleError) as err:
        send_invoice(db, "INV-99999", "U-0097")
    assert err.value.status_code == 404


# ------------------------------------------------------------------ payments
def test_a_payment_reduces_the_balance_and_posts_bank_against_receivable(db):
    inv = sent(db)
    p = pay(db, inv, "500000", date(2026, 4, 20), "UTR9")
    assert p.payment_id == "PAY-00001" and p.amount == D("500000.00")
    assert (inv.status, inv.amount_paid, inv.balance_due, inv.last_payment_date) == (PARTIALLY_PAID, D("500000.00"), D("1368530.00"), date(2026, 4, 20))
    entry = db.get(JournalEntry, p.ledger_entry_id)
    assert (entry.source_type, entry.source_id, entry.entry_date) == ("INVOICE_PAYMENT", p.payment_id, date(2026, 4, 20))
    assert bal(db, BANK) == D("500000.00") and bal(db, RECEIVABLE) == D("1368530.00")


def test_paying_in_full_marks_it_paid_and_clears_the_receivable(db):
    inv = sent(db)
    pay(db, inv, "1000000", date(2026, 4, 10), "A")
    pay(db, inv, "868530", date(2026, 4, 25), "B")
    assert (inv.status, inv.balance_due, inv.amount_paid, inv.last_payment_date) == (PAID, D("0.00"), D("1868530.00"), date(2026, 4, 25))
    assert bal(db, RECEIVABLE) == 0 and bal(db, BANK) == D("1868530.00")


@pytest.mark.parametrize(
    "setup, amount, day, mode, ref, status, fragment",
    [
        ("sent", "1868530.01", date(2026, 4, 20), "NEFT", "R", 422, "more than the balance due"),
        ("sent", "0", date(2026, 4, 20), "NEFT", "R", 422, "more than zero"),
        ("sent", "-5", date(2026, 4, 20), "NEFT", "R", 422, "more than zero"),
        ("sent", "10", date(2026, 3, 31), "NEFT", "R", 422, "before the invoice"),
        ("sent", "10", date(2026, 4, 20), "CASH", "R", 422, "payment_mode"),
        ("sent", "10", date(2026, 4, 20), "NEFT", " ", 422, "reference"),
        ("draft", "10", date(2026, 4, 20), "NEFT", "R", 409, "DRAFT"),
    ],
)
def test_bad_payments_are_refused_and_change_nothing(db, setup, amount, day, mode, ref, status, fragment):
    inv = sent(db) if setup == "sent" else make(db)
    before = (entries(db), inv.balance_due, inv.status)
    with pytest.raises(BusinessRuleError, match=fragment) as err:
        record_payment(db, inv.invoice_id, day, amount, mode, ref, "U-0097")
    assert err.value.status_code == status
    assert (entries(db), inv.balance_due, inv.status) == before


def test_a_paid_or_cancelled_invoice_takes_no_more_money(db):
    paid = sent(db)
    pay(db, paid, "1868530")
    with pytest.raises(BusinessRuleError, match="fully paid"):
        pay(db, paid, "1", ref="X")
    gone = sent(db)
    cancel_invoice(db, gone.invoice_id, "U-0097", "duplicate", date(2026, 4, 2))
    with pytest.raises(BusinessRuleError, match="CANCELLED"):
        pay(db, gone, "1", ref="Y")


# ------------------------------------------------------------------ cancelling
def test_cancelling_a_draft_posts_nothing(db):
    inv = make(db)
    cancel_invoice(db, inv.invoice_id, "U-0097", "client changed mind")
    assert inv.status == CANCELLED and inv.balance_due == 0 and entries(db) == 0


def test_cancelling_a_sent_invoice_reverses_its_entry_and_keeps_the_history(db):
    inv = sent(db)
    cancel_invoice(db, inv.invoice_id, "U-0097", "wrong client", date(2026, 4, 3))
    assert inv.status == CANCELLED and inv.balance_due == 0
    assert entries(db) == 2  # the original entry is still there, plus its mirror image
    rev = db.get(JournalEntry, "JE-000002")
    assert rev.source_id == "REV-JE-000001" and "INV/2026-27/0001 cancelled: wrong client" in rev.description
    assert (bal(db, RECEIVABLE), bal(db, GST), bal(db, 4001)) == (0, 0, 0)
    assert account_balance(db, RECEIVABLE, DAY)["balance"] == D("1868530.00")  # history still shows what was owed


def test_an_invoice_with_receipts_cannot_be_cancelled_and_cancel_is_once_only(db):
    inv = sent(db)
    pay(db, inv, "100")
    with pytest.raises(BusinessRuleError, match="receipts") as err:
        cancel_invoice(db, inv.invoice_id, "U-0097", "x")
    assert err.value.status_code == 409
    other = sent(db)
    cancel_invoice(db, other.invoice_id, "U-0097", "x", date(2026, 4, 2))
    with pytest.raises(BusinessRuleError, match="already cancelled"):
        cancel_invoice(db, other.invoice_id, "U-0097", "x")


# ------------------------------------------------------------------ overdue
def test_mark_overdue_only_touches_open_invoices_past_due(db):
    c = client_of(db, "DOMESTIC")
    late, part, paid, draft, fresh = sent(db, client=c), sent(db, client=c), sent(db, client=c), make(db, c), sent(db, client=c, day=date(2026, 6, 1))
    pay(db, part, "100")
    pay(db, paid, paid.total_amount)
    assert mark_overdue(db, date(2026, 5, 20)) == 2  # late and part: due 1 April + 30 days
    assert (late.status, part.status, paid.status, draft.status, fresh.status) == (OVERDUE, OVERDUE, PAID, DRAFT, SENT)
    assert mark_overdue(db, date(2026, 5, 20)) == 0  # nothing left to change


def test_an_overdue_invoice_still_collects_and_ends_paid(db):
    inv = sent(db)
    mark_overdue(db, date(2026, 6, 1))
    pay(db, inv, "100", date(2026, 6, 2), "A")
    assert inv.status == OVERDUE
    pay(db, inv, inv.balance_due, date(2026, 6, 3), "B")
    assert inv.status == PAID


# ------------------------------------------------------------------ receivables and check 3
def test_receivables_list_who_owes_what(db):
    a, b, c = client_of(db, "DOMESTIC", 0), client_of(db, "DOMESTIC", 1), client_of(db, "EXPORT", 0)
    a1, a2 = sent(db, client=a, price="1000"), sent(db, client=a, price="2000")  # a owes 1180 + 2360
    pay(db, a1, "180")
    b1 = sent(db, client=b, price="10000")  # b owes 11800 (the biggest)
    c1 = sent(db, client=c, price="500")  # c owes 500, no GST
    make(db, a, price="999999")  # a draft: not owed
    cancelled = sent(db, client=c, price="777")
    cancel_invoice(db, cancelled.invoice_id, "U-0097", "x", date(2026, 4, 2))
    paid = sent(db, client=b, price="100")
    pay(db, paid, "118")
    mark_overdue(db, date(2026, 5, 20))  # a1, a2, b1, c1 are all past due by then
    rows = receivables(db)
    assert [(r["client_id"], r["open_invoices"], r["balance_due"]) for r in rows] == [
        (b.client_id, 1, D("11800.00")), (a.client_id, 2, D("3360.00")), (c.client_id, 1, D("500.00"))
    ]
    assert rows[1]["overdue_balance"] == D("3360.00") and rows[1]["oldest_due_date"] == date(2026, 5, 1)
    assert [i.invoice_id for i in client_open_invoices(db, a.client_id)] == [a1.invoice_id, a2.invoice_id]
    with pytest.raises(BusinessRuleError) as err:
        client_open_invoices(db, "CL-999")
    assert err.value.status_code == 404


def test_check_3_the_ledger_receivable_equals_the_open_invoices(db):
    a, b = client_of(db, "DOMESTIC", 0), client_of(db, "EXPORT", 0)
    one, two, three = sent(db, client=a, price="12345.67"), sent(db, client=b, price="9999.99"), sent(db, client=a, price="500")
    make(db, a, price="50000")  # a draft
    pay(db, one, "1000.50", date(2026, 4, 10))
    pay(db, two, "10000", date(2026, 4, 11))
    cancel_invoice(db, three.invoice_id, "U-0097", "x", date(2026, 4, 12))
    check = reconcile_receivables(db)
    assert check["matches"] and check["difference"] == 0
    assert check["ledger_receivable"] == check["open_invoices_total"] == D("13567.50")  # 12346 + 2222 GST (both whole rupees) - 1000.50 received


def test_check_3_notices_when_the_books_and_the_invoices_disagree(db):
    from app.services.ledger import LineIn, create_journal_entry

    sent(db)
    create_journal_entry(db, [LineIn(RECEIVABLE, debit="100"), LineIn(4900, credit="100")], DAY, "stray", "MANUAL", "MJ-0001", "U-0001")
    check = reconcile_receivables(db)
    assert not check["matches"] and check["difference"] == D("100.00")


# ------------------------------------------------------------------ the loader accepts the official files when they arrive
def test_the_loader_skips_optional_tables_whose_files_are_missing(tmp_path):
    from scripts import seed

    for model, name in seed.LOAD_ORDER:
        if name not in seed.OPTIONAL:
            (tmp_path / f"{name}.csv").write_text("x\n")
    (tmp_path / "invoice_items.csv").write_text("x\n")  # a child file without its parent file
    names = [n for _, n in seed.available_tables(tmp_path)]
    assert "invoice_items" not in names and "invoices" not in names and "journal_entries" not in names
    (tmp_path / "invoices.csv").write_text("x\n")
    assert "invoice_items" in [n for _, n in seed.available_tables(tmp_path)]
    (tmp_path / "roles.csv").unlink()
    with pytest.raises(FileNotFoundError):
        seed.available_tables(tmp_path)


# ------------------------------------------------------------------ the API, end to end
def api_invoice(client, db_client_id, price=1583500, **over):
    body = {"client_id": db_client_id, "invoice_date": "2026-04-01", "created_by": "U-0097", "po_number": "PO-1", "items": [{"description": "Annual maintenance contract", "quantity": 1, "unit_price": price}], **over}
    return client.post("/invoices", json=body)


@pytest.fixture
def domestic_id(db):
    return client_of(db, "DOMESTIC").client_id


def test_api_invoice_life_cycle(client, domestic_id):
    r = api_invoice(client, domestic_id)
    assert r.status_code == 201, r.text
    inv = r.json()
    assert inv["status"] == "DRAFT" and Decimal(inv["total_amount"]) == D("1868530.00") and inv["items"][0]["line_no"] == 1 and inv["po_number"] == "PO-1"
    assert client.get("/receivables").json() == []  # a draft is not owed

    sent_inv = client.post(f"/invoices/{inv['invoice_id']}/send", json={"created_by": "U-0097"})
    assert sent_inv.status_code == 200 and sent_inv.json()["status"] == "SENT" and sent_inv.json()["ledger_entry_id"] == "JE-000001"
    assert client.post(f"/invoices/{inv['invoice_id']}/send", json={"created_by": "U-0097"}).status_code == 409
    assert Decimal(client.get("/accounts/1100/balance").json()["balance"]) == D("1868530.00")

    p = client.post(f"/invoices/{inv['invoice_id']}/payments", json={"payment_date": "2026-04-20", "amount": "868530", "payment_mode": "NEFT", "reference_no": "UTR1", "received_by": "U-0097"})
    assert p.status_code == 201 and p.json()["payment_id"] == "PAY-00001"
    detail = client.get(f"/invoices/{inv['invoice_id']}").json()
    assert detail["status"] == "PARTIALLY_PAID" and Decimal(detail["balance_due"]) == 1000000 and len(detail["payments"]) == 1
    owed = client.get("/receivables").json()
    assert [(r["client_id"], r["open_invoices"], Decimal(r["balance_due"])) for r in owed] == [(domestic_id, 1, D("1000000.00"))]
    assert client.get(f"/receivables/{domestic_id}").json()[0]["invoice_id"] == inv["invoice_id"]
    rec = client.get("/receivables/reconciliation").json()
    assert rec["matches"] is True and Decimal(rec["difference"]) == 0

    c = client.post(f"/invoices/{inv['invoice_id']}/cancel", json={"created_by": "U-0097", "reason": "x"})
    assert c.status_code == 409  # it has receipts


def test_api_cancel_a_sent_invoice(client, domestic_id):
    inv = api_invoice(client, domestic_id).json()
    client.post(f"/invoices/{inv['invoice_id']}/send", json={"created_by": "U-0097"})
    r = client.post(f"/invoices/{inv['invoice_id']}/cancel", json={"created_by": "U-0097", "reason": "wrong client", "entry_date": "2026-04-02"})
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    assert Decimal(client.get("/accounts/1100/balance").json()["balance"]) == 0
    assert client.get("/journal-entries", params={"source_type": "invoice"}).json()["total"] == 1
    assert client.get("/receivables/reconciliation").json()["matches"] is True


def test_api_refusals_leave_no_trace(client, domestic_id):
    inv = api_invoice(client, domestic_id).json()
    client.post(f"/invoices/{inv['invoice_id']}/send", json={"created_by": "U-0097"})
    before = client.get("/journal-entries").json()["total"]
    over = client.post(f"/invoices/{inv['invoice_id']}/payments", json={"payment_date": "2026-04-20", "amount": "9999999", "payment_mode": "NEFT", "reference_no": "U", "received_by": "U-0097"})
    assert over.status_code == 422 and "more than the balance due" in over.json()["detail"]
    assert client.get("/journal-entries").json()["total"] == before
    assert client.get(f"/invoices/{inv['invoice_id']}").json()["status"] == "SENT"


@pytest.mark.parametrize(
    "path, body, status",
    [
        ("/invoices", {"client_id": "CL-999", "invoice_date": "2026-04-01", "created_by": "U", "items": [{"description": "x", "unit_price": 5}]}, 404),
        ("/invoices", {"client_id": "CL-001", "invoice_date": "2026-04-01", "created_by": "U", "items": []}, 422),
        ("/invoices", {"client_id": "CL-001", "invoice_date": "2026-04-01", "created_by": "U", "items": [{"description": "x", "unit_price": 0}]}, 422),
        ("/invoices", {"client_id": "CL-001", "invoice_date": "soon", "created_by": "U", "items": [{"description": "x", "unit_price": 5}]}, 422),
        ("/invoices/INV-99999/send", {"created_by": "U"}, 404),
        ("/invoices/INV-99999/cancel", {"created_by": "U", "reason": "x"}, 404),
        ("/invoices/INV-99999/payments", {"payment_date": "2026-04-20", "amount": "5", "payment_mode": "NEFT", "reference_no": "R", "received_by": "U"}, 404),
        ("/invoices/INV-99999/payments", {"payment_date": "2026-04-20", "amount": "5", "payment_mode": "CASH", "reference_no": "R", "received_by": "U"}, 422),
    ],
)
def test_api_bad_requests(client, path, body, status):
    assert client.post(path, json=body).status_code == status


def test_api_lists_and_mark_overdue(client, domestic_id):
    a = api_invoice(client, domestic_id).json()
    b = api_invoice(client, domestic_id).json()
    client.post(f"/invoices/{a['invoice_id']}/send", json={"created_by": "U-0097"})
    assert client.get("/invoices").json()["total"] == 2
    assert client.get("/invoices", params={"status": "draft"}).json()["total"] == 1
    assert client.get("/invoices", params={"client_id": domestic_id, "status": "SENT"}).json()["items"][0]["invoice_id"] == a["invoice_id"]
    assert client.get("/invoices/INV-99999").status_code == 404
    assert client.get("/receivables/CL-999").status_code == 404
    assert client.post("/invoices/mark-overdue", params={"on": "2026-06-30"}).json() == {"marked_overdue": 1}
    assert client.get(f"/invoices/{a['invoice_id']}").json()["status"] == "OVERDUE"
    assert client.get(f"/invoices/{b['invoice_id']}").json()["status"] == "DRAFT"
