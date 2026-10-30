from datetime import date
from decimal import Decimal

import pytest

from app.models import ChartOfAccount, JournalLine
from app.services.ledger import (
    create_journal_entry,
    account_balance,
    update_posted_entry,
    delete_posted_entry,
)


@pytest.fixture
def ledger_accounts(db):
    accounts = [
        ChartOfAccount(
            account_code="1000",
            account_name="Cash",
            account_type="ASSET",
            normal_balance="DEBIT",
            is_active=True,
        ),
        ChartOfAccount(
            account_code="3000",
            account_name="Capital",
            account_type="EQUITY",
            normal_balance="CREDIT",
            is_active=True,
        ),
    ]
    db.add_all(accounts)
    db.commit()
    return accounts


def test_balanced_journal_entry_is_created(db, ledger_accounts):
    entry = create_journal_entry(
        db,
        date(2026, 4, 30),
        "Initial capital",
        [
            {"account_code": "1000", "debit": "1000.00"},
            {"account_code": "3000", "credit": "1000.00"},
        ],
    )
    db.commit()

    assert entry.status == "POSTED"


def test_unbalanced_journal_entry_is_rejected(db, ledger_accounts):
    with pytest.raises(ValueError, match="Unbalanced journal entry"):
        create_journal_entry(
            db,
            date(2026, 4, 30),
            "Unbalanced test",
            [
                {"account_code": "1000", "debit": "1000.00"},
                {"account_code": "3000", "credit": "900.00"},
            ],
        )


def test_account_balance_uses_normal_balance(db, ledger_accounts):
    create_journal_entry(
        db,
        date(2026, 4, 30),
        "Initial capital",
        [
            {"account_code": "1000", "debit": "1000.00"},
            {"account_code": "3000", "credit": "1000.00"},
        ],
    )
    db.commit()

    assert account_balance(db, "1000", date(2026, 4, 30)) == Decimal("1000.00")
    assert account_balance(db, "3000", date(2026, 4, 30)) == Decimal("1000.00")


def test_posted_entry_can_be_reversed(db, ledger_accounts):
    original = create_journal_entry(
        db,
        date(2026, 4, 30),
        "Initial capital",
        [
            {"account_code": "1000", "debit": "1000.00"},
            {"account_code": "3000", "credit": "1000.00"},
        ],
    )
    db.commit()

    reversal = create_journal_entry(
        db,
        date(2026, 4, 30),
        "Reverse initial capital",
        [
            {"account_code": "1000", "credit": "1000.00"},
            {"account_code": "3000", "debit": "1000.00"},
        ],
        reversal_of_entry_id=original.entry_id,
    )
    db.commit()

    assert reversal.reversal_of_entry_id == original.entry_id
    assert account_balance(db, "1000", date(2026, 4, 30)) == Decimal("0.00")
    assert account_balance(db, "3000", date(2026, 4, 30)) == Decimal("0.00")


def test_posted_entry_update_helper_rejects_changes():
    with pytest.raises(ValueError, match="immutable"):
        update_posted_entry()


def test_posted_entry_delete_helper_rejects_deletion():
    with pytest.raises(ValueError, match="cannot be deleted"):
        delete_posted_entry()

def test_posted_entry_cannot_be_edited_through_session(db, ledger_accounts):
    entry = create_journal_entry(
        db,
        date(2026, 4, 30),
        "Original entry",
        [
            {"account_code": "1000", "debit": "1000.00"},
            {"account_code": "3000", "credit": "1000.00"},
        ],
    )
    db.commit()

    entry.description = "Changed entry"

    with pytest.raises(ValueError, match="immutable"):
        db.flush()

    db.rollback()


def test_posted_entry_cannot_be_deleted_through_session(db, ledger_accounts):
    entry = create_journal_entry(
        db,
        date(2026, 4, 30),
        "Original entry",
        [
            {"account_code": "1000", "debit": "1000.00"},
            {"account_code": "3000", "credit": "1000.00"},
        ],
    )
    db.commit()

    db.delete(entry)

    with pytest.raises(ValueError, match="cannot be deleted"):
        db.flush()

    db.rollback()


def test_posted_journal_line_cannot_be_edited_through_session(
    db, ledger_accounts
):
    entry = create_journal_entry(
        db,
        date(2026, 4, 30),
        "Original entry",
        [
            {"account_code": "1000", "debit": "1000.00"},
            {"account_code": "3000", "credit": "1000.00"},
        ],
    )
    db.commit()

    line = db.query(JournalLine).filter_by(entry_id=entry.entry_id).first()
    line.debit = Decimal("2000.00")

    with pytest.raises(ValueError, match="cannot be edited"):
        db.flush()

    db.rollback()


def test_posted_journal_line_cannot_be_deleted_through_session(
    db, ledger_accounts
):
    entry = create_journal_entry(
        db,
        date(2026, 4, 30),
        "Original entry",
        [
            {"account_code": "1000", "debit": "1000.00"},
            {"account_code": "3000", "credit": "1000.00"},
        ],
    )
    db.commit()

    line = db.query(JournalLine).filter_by(entry_id=entry.entry_id).first()
    db.delete(line)

    with pytest.raises(ValueError, match="cannot be deleted"):
        db.flush()

    db.rollback()

def test_new_line_cannot_be_added_to_posted_entry(db, ledger_accounts):
    entry = create_journal_entry(
        db,
        date(2026, 4, 30),
        "Original entry",
        [
            {"account_code": "1000", "debit": "1000.00"},
            {"account_code": "3000", "credit": "1000.00"},
        ],
    )
    db.commit()

    new_line = JournalLine(
        line_id="JL-TEST-NEW-LINE",
        entry_id=entry.entry_id,
        account_code="1000",
        description="Attempted extra line",
        debit=Decimal("10.00"),
        credit=Decimal("0.00"),
    )
    db.add(new_line)

    with pytest.raises(ValueError, match="Cannot add lines to a posted journal entry"):
        db.flush()

    db.rollback()
