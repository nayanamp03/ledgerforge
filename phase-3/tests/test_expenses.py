from collections import defaultdict
from decimal import Decimal
from pathlib import Path

import pandas as pd
from sqlalchemy import select

from app.config import settings
from app.models import JournalEntry, JournalLine

D = Decimal


def new_bill(client, auth_headers, reference="TASK11-TEST-001"):
    return client.post(
        "/expenses",
        headers=auth_headers("ACCOUNTANT"),
        json={
            "expense_date": "2026-11-01",
            "category_account": "5101",
            "vendor_id": "V-001",
            "bill_reference": reference,
            "description": "Task 11 test expense",
            "amount_excl_gst": "1000.00",
            "gst_rate_percent": "18",
            "due_date": "2026-12-01",
        },
    )


def test_bill_cannot_be_paid_before_approval(client, auth_headers):
    response = new_bill(client, auth_headers)

    assert response.status_code == 201, response.text

    expense = response.json()
    assert expense["status"] == "SUBMITTED"

    payment = client.post(
        f"/expenses/{expense['expense_id']}/payments",
        headers=auth_headers("ACCOUNTANT"),
        json={
            "paid_date": "2026-11-02",
            "payment_mode": "BANK",
        },
    )

    assert payment.status_code == 409, payment.text


def test_approval_and_payment_post_correct_accounting(
    client,
    db,
    auth_headers,
):
    response = new_bill(
        client,
        auth_headers,
        "TASK11-ACCOUNTING-001",
    )

    assert response.status_code == 201, response.text

    expense = response.json()
    expense_id = expense["expense_id"]

    approved = client.post(
        f"/expenses/{expense_id}/approve",
        headers=auth_headers("ADMIN"),
    )

    assert approved.status_code == 200, approved.text

    approved_expense = approved.json()
    assert approved_expense["status"] == "APPROVED"

    bill_entry = db.get(
        JournalEntry,
        approved_expense["ledger_entry_id"],
    )

    bill_lines = db.scalars(
        select(JournalLine)
        .where(JournalLine.entry_id == bill_entry.entry_id)
        .order_by(JournalLine.line_no)
    ).all()

    assert [
        (
            line.account_code,
            D(line.debit),
            D(line.credit),
        )
        for line in bill_lines
    ] == [
        ("5101", D("1000.00"), D("0.00")),
        ("1200", D("180.00"), D("0.00")),
        ("2001", D("0.00"), D("1180.00")),
    ]

    payment = client.post(
        f"/expenses/{expense_id}/payments",
        headers=auth_headers("ACCOUNTANT"),
        json={
            "paid_date": "2026-11-02",
            "payment_mode": "BANK",
        },
    )

    assert payment.status_code == 200, payment.text

    paid_expense = payment.json()
    assert paid_expense["status"] == "PAID"

    payment_entry = db.get(
        JournalEntry,
        paid_expense["payment_ledger_entry_id"],
    )

    payment_lines = db.scalars(
        select(JournalLine)
        .where(JournalLine.entry_id == payment_entry.entry_id)
        .order_by(JournalLine.line_no)
    ).all()

    assert [
        (
            line.account_code,
            D(line.debit),
            D(line.credit),
        )
        for line in payment_lines
    ] == [
        ("2001", D("1180.00"), D("0.00")),
        ("1001", D("0.00"), D("1180.00")),
    ]

    assert payment_entry.source_type == "EXPENSE_PAYMENT"
    assert payment_entry.source_id == expense_id

    duplicate_payment = client.post(
        f"/expenses/{expense_id}/payments",
        headers=auth_headers("ACCOUNTANT"),
        json={
            "paid_date": "2026-11-02",
            "payment_mode": "BANK",
        },
    )

    assert duplicate_payment.status_code == 409


def test_duplicate_vendor_bill_reference_is_rejected(
    client,
    auth_headers,
):
    first = new_bill(
        client,
        auth_headers,
        "TASK11-DUPLICATE-001",
    )

    assert first.status_code == 201, first.text

    duplicate = new_bill(
        client,
        auth_headers,
        "  task11-duplicate-001  ",
    )

    assert duplicate.status_code == 409, duplicate.text


def test_monthly_vendor_spend_matches_expenses_csv(
    client,
    auth_headers,
):
    response = client.get(
        "/reports/expenses/monthly",
        headers=auth_headers("ACCOUNTANT"),
    )

    assert response.status_code == 200, response.text

    source = pd.read_csv(
        Path(settings.data_dir) / "expenses.csv",
        dtype=str,
        keep_default_na=False,
    )

    vendors = pd.read_csv(
        Path(settings.data_dir) / "vendors.csv",
        dtype=str,
        keep_default_na=False,
    )

    vendor_names = dict(
        zip(
            vendors["vendor_id"],
            vendors["vendor_name"],
        )
    )

    expected = defaultdict(lambda: D("0.00"))

    for row in source.to_dict("records"):
        month = row["expense_date"][:7]

        key = (
            month,
            row["vendor_id"],
            vendor_names[row["vendor_id"]],
        )

        expected[key] += D(row["total_amount"]).quantize(
            D("0.01")
        )

    actual = {
        (
            row["month"],
            row["vendor_id"],
            row["vendor_name"],
        ): D(row["total_spend"]).quantize(D("0.01"))
        for row in response.json()
    }

    assert actual == dict(expected)