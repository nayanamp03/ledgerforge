"""Task 9 and 10: books made entirely by this project's own code, not loaded from the official ledger."""
from decimal import Decimal

import pandas as pd
from sqlalchemy import func, select

from app.config import settings
from app.models import Invoice, JournalEntry, JournalLine, PayrollRun
from app.services import ledger
from scripts import demo_books, seed

D = Decimal


def official_lines_by_run():
    entries = pd.read_csv(f"{settings.data_dir}/journal_entries.csv", dtype=str, keep_default_na=False)
    lines = pd.read_csv(f"{settings.data_dir}/journal_lines.csv", dtype={"cost_center_department_id": str, "account_code": str}, keep_default_na=False)
    out = {}
    for _, e in entries[entries.source_type == "PAYROLL_RUN"].iterrows():
        rows = lines[lines.entry_id == e.entry_id]
        out[e.source_id] = sorted((r.account_code, r.cost_center_department_id or "", D(str(r.debit)).quantize(D("0.01")), D(str(r.credit)).quantize(D("0.01"))) for r in rows.itertuples())
    return out


def test_engine_payroll_mode_posts_all_18_runs_itself_and_equals_the_official_lines(db):
    seed.run(verbose=False, engine_payroll=True)
    db.expire_all()
    mine = db.scalars(select(JournalEntry).where(JournalEntry.source_type == "PAYROLL_RUN").order_by(JournalEntry.entry_id)).all()
    assert len(mine) == 18 and all(e.created_by == "ENGINE" for e in mine)
    assert min(e.entry_id for e in mine) > "JE-002524"  # new ids: these are NOT the official entries
    assert db.scalar(select(func.count()).select_from(JournalEntry)) == 2524 and db.scalar(select(func.count()).select_from(JournalLine)) == 6784
    official = official_lines_by_run()
    for e in mine:  # compare with the course CSV (an independent oracle), account by account, department by department
        ours = sorted((l.account_code, l.cost_center_department_id or "", l.debit, l.credit) for l in ledger.entry_lines(db, e.entry_id))
        assert ours == official[e.source_id], e.source_id
    assert {r.run_id: r.journal_entry_id for r in db.scalars(select(PayrollRun))} == {e.source_id: e.entry_id for e in mine}
    tb = ledger.trial_balance(db)
    assert tb["balanced"] and tb["equation_holds"]


def test_demo_story_leaves_the_books_balanced_and_reconciled(db):
    result = demo_books.run_demo(db)
    db.commit()
    assert result["draft_never_posted"] is True and result["after_part_payment"] == "PARTIALLY_PAID"
    assert result["invoice_a"][1] == "PAID" and result["invoice_b"][1] == "CANCELLED" and result["invoice_c"][1:] == ("DRAFT", None)
    assert result["reconciliation"]["matches"] is True and result["reconciliation"]["difference"] == 0
    assert result["trial_balance"]["balanced"] and result["trial_balance"]["equation_holds"]
    made = db.scalars(select(JournalEntry).where(JournalEntry.created_by == "DEMO")).all()
    kinds = sorted(e.source_type for e in made)
    assert kinds == ["INVOICE", "INVOICE", "INVOICE_PAYMENT", "INVOICE_PAYMENT", "MANUAL", "REVERSAL", "REVERSAL"]  # a draft added nothing
    assert db.scalar(select(Invoice).where(Invoice.invoice_id == result["invoice_c"][0])).ledger_entry_id is None
    # the manual entry and its reversal cancel out; the cancelled invoice and its reversal cancel out
    assert ledger.account_balance(db, "4001")["credit_total"] - ledger.account_balance(db, "4001")["debit_total"] > 0
