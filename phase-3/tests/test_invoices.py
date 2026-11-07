"""Task 10: clients, invoices, payments, receivables and check 3."""
from datetime import date
from decimal import Decimal

import pandas as pd
import pytest
from sqlalchemy import func, select

from app.config import settings
from app.models import Invoice, InvoicePayment, JournalEntry
from app.services.invoicing import build_invoice_lines
from app.services.ledger import entry_lines

D = Decimal

DOMESTIC, EXPORT = "CL-002", "CL-021"  # 45-day terms, 18% GST  /  30-day terms, no GST


def new_invoice(client, auth_headers, client_id=DOMESTIC, qty="10", price="1000.00", when="2026-10-05", account="4001", **extra):
    body = {"client_id": client_id, "invoice_date": when, "items": [{"description": "Consulting", "quantity": qty, "unit_price": price, "revenue_account": account}], **extra}
    return client.post("/invoices", json=body, headers=auth_headers("ACCOUNTANT"))


def balance(client, auth_headers, code):
    return D(client.get(f"/ledger/accounts/{code}/balance", headers=auth_headers("ACCOUNTANT")).json()["balance"])


def entries(db):
    return db.scalar(select(func.count()).select_from(JournalEntry))


# ---------------------------------------------------------------- the invoice
def test_domestic_invoice_adds_18_percent_gst_and_a_due_date_from_the_terms(
    client,
    auth_headers,
):
    r = new_invoice(client, auth_headers)
    assert r.status_code == 201, r.text
    inv = r.json()
    assert inv["status"] == "DRAFT" and inv["invoice_id"] == "INV-00744" and inv["invoice_number"] == "INV/2026-27/0221"
    assert (D(inv["subtotal"]), D(inv["gst_rate_percent"]), D(inv["gst_amount"]), D(inv["total_amount"])) == (D("10000.00"), D("18.00"), D("1800.00"), D("11800.00"))
    assert D(inv["balance_due"]) == D("11800.00") and inv["due_date"] == "2026-11-19" and inv["currency"] == "INR" and inv["ledger_entry_id"] is None
    assert [(i["line_no"], i["amount"]) for i in inv["items"]] == [(1, "10000.00")]


def test_export_invoice_has_no_gst(client, auth_headers):
    inv = new_invoice(client, auth_headers, EXPORT).json()
    assert D(inv["gst_amount"]) == 0 and D(inv["total_amount"]) == D(inv["subtotal"]) and inv["due_date"] == "2026-11-04"


def test_gst_is_rounded_half_up_to_2_places(client, auth_headers):
    inv = new_invoice(client, auth_headers, qty="1", price="333.33").json()  # 18% of 333.33 = 59.9994
    assert D(inv["gst_amount"]) == D("60.00") and D(inv["total_amount"]) == D("393.33")


@pytest.mark.parametrize("change", [
    {"client_id": "CL-999"}, {"items": []}, {"invoice_date": "not-a-date"}, {"surprise": 1},
    {"items": [{"description": "x1", "quantity": "0", "unit_price": "10", "revenue_account": "4001"}]},
    {"items": [{"description": "Rent", "quantity": "1", "unit_price": "10", "revenue_account": "5001"}]},  # an expense account is not income
    {"due_date": "2020-01-01"},
])
def test_bad_invoices_are_refused(client, auth_headers, change):
    body = {"client_id": DOMESTIC, "invoice_date": "2026-10-05", "items": [{"description": "Consulting", "quantity": "1", "unit_price": "100", "revenue_account": "4001"}], **change}
    assert client.post("/invoices", json=body, headers=auth_headers("ACCOUNTANT")).status_code in (404, 422)


def test_invoice_numbers_count_up_within_the_financial_year(client, auth_headers):
    a = new_invoice(client, auth_headers).json()["invoice_number"]
    b = new_invoice(client, auth_headers).json()["invoice_number"]
    c = new_invoice(client, auth_headers, when="2027-04-02", ).json()["invoice_number"]
    assert (a, b, c) == ("INV/2026-27/0221", "INV/2026-27/0222", "INV/2027-28/0001")


# ---------------------------------------------------------------- posting
def test_a_draft_invoice_never_posts(client, db, auth_headers):
    before = entries(db)
    ar_before = balance(client, auth_headers, "1100")
    inv = new_invoice(client, auth_headers).json()
    db.expire_all()
    assert entries(db) == before and balance(client, auth_headers, "1100") == ar_before


def test_sending_posts_receivable_income_and_gst(client, auth_headers):
    ar = balance(client, auth_headers, "1100")
    income = balance(client, auth_headers, "4001")
    gst = balance(client, auth_headers, "2200")

    inv = new_invoice(client, auth_headers).json()
    sent = client.post(
        f"/invoices/{inv['invoice_id']}/send",
        headers=auth_headers("ACCOUNTANT"),
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["status"] == "SENT" and sent.json()["ledger_entry_id"]
    entry = client.get(
        f"/ledger/entries/{sent.json()['ledger_entry_id']}",
        headers=auth_headers("ACCOUNTANT"),
    ).json()
    assert entry["source_type"] == "INVOICE" and entry["source_id"] == inv["invoice_id"] and entry["entry_date"] == "2026-10-05"
    assert [(l["account_code"], l["debit"], l["credit"]) for l in entry["lines"]] == [
        ("1100", "11800.00", "0.00"), ("4001", "0.00", "10000.00"), ("2200", "0.00", "1800.00")]
    assert (
        balance(client, auth_headers, "1100") == ar + 11800
        and balance(client, auth_headers, "4001") == income + 10000
        and balance(client, auth_headers, "2200") == gst + 1800
    )


def test_an_export_invoice_posts_two_lines_because_there_is_no_gst(
    client,
    auth_headers,
):
    sent = client.post(
        f"/invoices/{new_invoice(client, auth_headers, EXPORT).json()['invoice_id']}/send",
        headers=auth_headers("ACCOUNTANT"),
    ).json()
    assert len(client.get(f"/ledger/entries/{sent['ledger_entry_id']}", headers=auth_headers("ACCOUNTANT")).json()["lines"]) == 2


def test_an_invoice_can_only_be_sent_once(client, auth_headers):
    iid = new_invoice(client, auth_headers).json()["invoice_id"]
    assert client.post(
        f"/invoices/{iid}/send",
        headers=auth_headers("ACCOUNTANT"),
    ).status_code == 200
    assert client.post(
        f"/invoices/{iid}/send",
        headers=auth_headers("ACCOUNTANT"),
    ).status_code == 409


def test_our_posting_rule_reproduces_every_official_invoice_entry(db):
    posted = db.scalars(select(Invoice).where(Invoice.ledger_entry_id.is_not(None))).all()
    assert len(posted) == 687
    wrong = [i.invoice_id for i in posted
             if sorted((l.account_code, l.debit, l.credit) for l in build_invoice_lines(db, i)) != sorted((l.account_code, l.debit, l.credit) for l in entry_lines(db, i.ledger_entry_id))]
    assert wrong == []


def test_draft_and_cancelled_invoices_in_the_data_have_no_ledger_entry(db):
    for inv in db.scalars(select(Invoice).where(Invoice.status.in_(("DRAFT", "CANCELLED")))):
        assert inv.ledger_entry_id is None, inv.invoice_id
        assert db.scalar(select(func.count()).select_from(JournalEntry).where(JournalEntry.source_type == "INVOICE", JournalEntry.source_id == inv.invoice_id)) == 0


# ---------------------------------------------------------------- payments
def sent_invoice(client, auth_headers, **kw):
    iid = new_invoice(client, auth_headers, **kw).json()["invoice_id"]
    client.post(
        f"/invoices/{iid}/send",
        headers=auth_headers("ACCOUNTANT"),
    )
    return iid


def pay(
    client,
    auth_headers,
    iid,
    amount,
    when="2026-10-20",
    mode="Bank Transfer",
    ref="UTR100",
):
    return client.post(
        f"/invoices/{iid}/payments",
        json={
            "amount": amount,
            "payment_date": when,
            "payment_mode": mode,
            "reference_no": ref,
        },
        headers=auth_headers("ACCOUNTANT"),
    )


def test_a_payment_reduces_the_balance_due_and_moves_money_from_receivable_to_bank(
    client,
    auth_headers,
):
    iid = sent_invoice(client, auth_headers)
    bank = balance(client, auth_headers, "1001")
    ar = balance(client, auth_headers, "1100")
    r = pay(client, auth_headers, iid, "4000.00")
    assert r.status_code == 201, r.text
    p = r.json()
    inv = client.get(f"/invoices/{iid}", headers=auth_headers("ACCOUNTANT")).json()
    assert (D(inv["amount_paid"]), D(inv["balance_due"]), inv["status"]) == (D("4000.00"), D("7800.00"), "PARTIALLY_PAID")
    entry = client.get(f"/ledger/entries/{p['ledger_entry_id']}", headers=auth_headers("ACCOUNTANT")).json()
    assert [(l["account_code"], l["debit"], l["credit"]) for l in entry["lines"]] == [("1001", "4000.00", "0.00"), ("1100", "0.00", "4000.00")]
    assert entry["source_type"] == "INVOICE_PAYMENT" and p["payment_id"] == "PAY-00710"
    assert balance(client, auth_headers, "1001") == bank + 4000
    assert balance(client, auth_headers, "1100") == ar - 4000


def test_paying_the_rest_makes_it_paid(client, auth_headers):
    iid = sent_invoice(client, auth_headers)
    pay(client, auth_headers, iid, "4000.00")
    assert pay(
        client,
        auth_headers,
        iid,
        "7800.00",
        ref="UTR101",
    ).status_code == 201
    inv = client.get(f"/invoices/{iid}", headers=auth_headers("ACCOUNTANT")).json()
    assert inv["status"] == "PAID" and D(inv["balance_due"]) == 0 and D(inv["amount_paid"]) == D("11800.00")


@pytest.mark.parametrize("amount, status", [("11800.01", 422), ("0", 422), ("-5", 422)])
def test_bad_payment_amounts_are_refused(client, auth_headers, amount, status):
    iid = sent_invoice(client, auth_headers)
    assert pay(client, auth_headers, iid, amount).status_code == status
    assert D(client.get(f"/invoices/{iid}", headers=auth_headers("ACCOUNTANT")).json()["balance_due"]) == D("11800.00")


def test_payments_are_only_accepted_for_open_invoices(client, auth_headers):
    draft = new_invoice(client, auth_headers).json()["invoice_id"]
    assert pay(client, auth_headers, draft, "100").status_code == 409
    paid = sent_invoice(client, auth_headers)
    pay(client, auth_headers, paid, "11800.00")
    assert pay(client, auth_headers, paid, "1").status_code == 409
    assert pay(client, auth_headers, "INV-99999", "1").status_code == 404
    assert pay(
        client,
        auth_headers,
        sent_invoice(client, auth_headers),
        "100",
        when="2026-09-01",
    ).status_code == 422  # dated before the invoice


# ---------------------------------------------------------------- cancelling
def test_cancelling_a_draft_leaves_the_ledger_alone(
    client,
    db,
    auth_headers,
):
    iid = new_invoice(client, auth_headers).json()["invoice_id"]
    before = entries(db)
    r = client.post(f"/invoices/{iid}/cancel", json={"reason": "Client changed mind"}, headers=auth_headers("ACCOUNTANT"))
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    db.expire_all()
    assert entries(db) == before


def test_cancelling_a_sent_invoice_posts_a_reversal_and_deletes_nothing(
    client,
    db,
    auth_headers,
):
    ar = balance(client, auth_headers, "1100")
    income = balance(client, auth_headers, "4001")
    iid = sent_invoice(client, auth_headers)
    sent = client.get(f"/invoices/{iid}", headers=auth_headers("ACCOUNTANT")).json()
    assert balance(client, auth_headers, "1100") == ar + 11800
    assert balance(client, auth_headers, "4001") == income + 10000
    r = client.post(f"/invoices/{iid}/cancel", json={"reason": "Wrong client", "cancel_date": "2026-10-10"}, headers=auth_headers("ACCOUNTANT"))
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED" and D(r.json()["balance_due"]) == 0
    assert balance(client, auth_headers, "1100") == ar  # receivable and income are back to where they were
    assert balance(client, auth_headers, "4001") == income
    original = client.get(f"/ledger/entries/{sent['ledger_entry_id']}", headers=auth_headers("ACCOUNTANT"))
    assert original.status_code == 200  # the original entry is still in the books
    reversals = client.get("/ledger/entries", params={"source_type": "REVERSAL"}, headers=auth_headers("ACCOUNTANT")).json()["items"]
    assert reversals[-1]["description"].startswith(f"Reversal of {sent['ledger_entry_id']}") and "Wrong client" in reversals[-1]["description"]
    assert reversals[-1]["entry_date"] == "2026-10-10"


def test_invoices_with_payments_or_already_cancelled_cannot_be_cancelled(
    client,
    auth_headers,
):
    part = sent_invoice(client, auth_headers)
    pay(client, auth_headers, part, "100")
    assert client.post(f"/invoices/{part}/cancel", json={"reason": "Too late"}, headers=auth_headers("ACCOUNTANT")).status_code == 409
    done = sent_invoice(client, auth_headers)
    pay(client, auth_headers, done, "11800.00")
    assert client.post(f"/invoices/{done}/cancel", json={"reason": "Too late"}, headers=auth_headers("ACCOUNTANT")).status_code == 409
    gone = new_invoice(client, auth_headers).json()["invoice_id"]
    client.post(f"/invoices/{gone}/cancel", json={"reason": "First time"}, headers=auth_headers("ACCOUNTANT"))
    assert client.post(f"/invoices/{gone}/cancel", json={"reason": "Second time"}, headers=auth_headers("ACCOUNTANT")).status_code == 409


def test_an_invoice_from_the_opening_balance_has_no_entry_to_reverse(
    client,
    db,
    auth_headers,
):
    carried = db.scalar(select(Invoice).where(Invoice.carried_in_from_prior_period == "Y", Invoice.status == "OVERDUE"))
    r = client.post(f"/invoices/{carried.invoice_id}/cancel", json={"reason": "Test"}, headers=auth_headers("ACCOUNTANT"))
    assert r.status_code == 409 and "opening balance" in r.json()["detail"]


# ---------------------------------------------------------------- overdue
def test_late_invoices_become_overdue_and_can_still_be_paid(
    client,
    auth_headers,
):
    iid = sent_invoice(client, auth_headers)  # due 2026-11-19
    r = client.post("/invoices/mark-overdue", params={"as_of": "2026-12-01"}, headers=auth_headers("ACCOUNTANT")).json()
    assert r["marked_overdue"] >= 1 and client.get(f"/invoices/{iid}", headers=auth_headers("ACCOUNTANT")).json()["status"] == "OVERDUE"
    pay(client, auth_headers, iid, "1000.00")
    assert client.get(f"/invoices/{iid}", headers=auth_headers("ACCOUNTANT")).json()["status"] == "OVERDUE"  # still late until paid in full
    pay(
        client,
        auth_headers,
        iid,
        "10800.00",
        when="2026-12-05",
        ref="UTR102",
    )
    assert client.get(f"/invoices/{iid}", headers=auth_headers("ACCOUNTANT")).json()["status"] == "PAID"


def test_an_invoice_not_yet_due_is_not_marked_overdue(client, auth_headers):
    iid = sent_invoice(client, auth_headers)
    client.post("/invoices/mark-overdue", params={"as_of": "2026-11-19"}, headers=auth_headers("ACCOUNTANT"))  # the due date itself is not late
    assert client.get(f"/invoices/{iid}", headers=auth_headers("ACCOUNTANT")).json()["status"] == "SENT"


# ---------------------------------------------------------------- receivables and check 3
def test_receivables_list_is_correct_for_three_clients(client, auth_headers):
    rows = {r["client_id"]: r for r in client.get("/receivables", params={"as_of": "2026-09-30"}, headers=auth_headers("ACCOUNTANT")).json()}
    assert len(rows) == 22
    assert (rows["CL-002"]["open_invoices"], D(rows["CL-002"]["balance_due"]), D(rows["CL-002"]["overdue_amount"])) == (6, D("17671562.00"), D("0.00"))
    assert (rows["CL-016"]["open_invoices"], D(rows["CL-016"]["balance_due"]), D(rows["CL-016"]["overdue_amount"])) == (4, D("14464440.00"), D("1647280.00"))
    assert (rows["CL-008"]["open_invoices"], D(rows["CL-008"]["balance_due"])) == (5, D("14211212.00"))
    ordered = [D(r["balance_due"]) for r in client.get("/receivables", headers=auth_headers("ACCOUNTANT")).json()]
    assert ordered == sorted(ordered, reverse=True)  # biggest debtor first


def test_receivables_agree_with_the_csv_for_every_client(client, auth_headers):
    inv = pd.read_csv(f"{settings.data_dir}/invoices.csv")
    expected = inv[inv.status.isin(["SENT", "PARTIALLY_PAID", "OVERDUE"])].groupby("client_id").balance_due.sum()
    got = {r["client_id"]: D(r["balance_due"]) for r in client.get("/receivables", headers=auth_headers("ACCOUNTANT")).json()}
    assert got == {k: D(str(v)).quantize(D("0.01")) for k, v in expected.items()}


def test_one_client_receivable_and_a_client_who_owes_nothing(client, auth_headers):
    r = client.get("/receivables/CL-002", headers=auth_headers("ACCOUNTANT")).json()
    assert r["open_invoices"] == len(r["invoices"]) == 6
    assert client.get("/receivables/CL-999", headers=auth_headers("ACCOUNTANT")).status_code == 404
    owes_nothing = next(c["client_id"] for c in client.get("/clients", headers=auth_headers("ACCOUNTANT")).json() if c["client_id"] not in {x["client_id"] for x in client.get("/receivables", headers=auth_headers("ACCOUNTANT")).json()})
    assert client.get(f"/receivables/{owes_nothing}", headers=auth_headers("ACCOUNTANT")).json()["balance_due"] in ("0", "0.00")


def test_check_3_the_ledger_receivable_equals_the_open_invoices(client, auth_headers):
    r = client.get("/receivables/reconciliation", headers=auth_headers("ACCOUNTANT")).json()
    assert r["matches"] is True and D(r["ledger_receivable_1100"]) == D(r["open_invoices_balance_due"]) == D("139394278.00") and r["open_invoice_count"] == 62


def test_check_3_still_holds_after_new_invoices_payments_and_cancellations(
    client,
    auth_headers,
):
    a = sent_invoice(client, auth_headers)
    b = sent_invoice(client, auth_headers, client_id=EXPORT)
    c = sent_invoice(client, auth_headers)
    pay(client, auth_headers, a, "5000.00")
    pay(client, auth_headers, b, "10000.00")  # the export invoice has no GST: total 10,000, so this pays it in full
    client.post(f"/invoices/{c}/cancel", json={"reason": "Duplicate"}, headers=auth_headers("ACCOUNTANT"))
    new_invoice(client, auth_headers)  # a draft that never posts
    r = client.get("/receivables/reconciliation", headers=auth_headers("ACCOUNTANT")).json()
    assert r["matches"] is True and D(r["difference"]) == 0


# ---------------------------------------------------------------- roles, lists
def test_invoice_endpoints_are_for_the_finance_team_only(
    client,
    auth_headers,
):
    assert client.get("/invoices").status_code == 401
    assert client.get(
        "/receivables",
        headers=auth_headers("HR"),
    ).status_code == 403
    assert client.post(
        "/invoices",
        json={},
        headers=auth_headers("EMPLOYEE", "EMP-0002"),
    ).status_code == 403


def test_clients_and_invoice_lists(client, auth_headers):
    assert len(client.get("/clients", headers=auth_headers("ACCOUNTANT")).json()) == 28 and client.get("/clients/CL-999", headers=auth_headers("ACCOUNTANT")).status_code == 404
    page = client.get("/invoices", params={"status": "overdue"}, headers=auth_headers("ACCOUNTANT")).json()
    assert page["total"] == 12 and all(i["status"] == "OVERDUE" for i in page["items"])
    assert client.get("/invoices", params={"page_size": 101}, headers=auth_headers("ACCOUNTANT")).status_code == 422
    assert client.get("/invoices/INV-99999", headers=auth_headers("ACCOUNTANT")).status_code == 404
    assert client.get("/invoices/INV-00691", headers=auth_headers("ACCOUNTANT")).json()["status"] == "PARTIALLY_PAID"