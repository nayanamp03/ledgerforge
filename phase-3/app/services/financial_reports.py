"""Task 15: the three core financial reports, built straight from the ledger (journal_lines + chart_of_accounts).

* Trial balance   : every posting account's debits and credits in a date range.
* Profit and loss : income - expenses in a date range, grouped under the parent accounts of the chart.
* Balance sheet   : assets, liabilities and equity on a date, plus profit that is not yet in equity.

GROUP ACCOUNTS (1000 Assets, 2000 Liabilities, 4000 Income, 5000 Expenses ...) are never posted to. They only add up their
children, and they are added up HERE, once, by walking the parent_code tree. The leaf accounts are the only source of numbers,
so nothing is counted twice. verify_not_double_counted() proves that no journal line points at a group account.

Only POSTED entries count. A reversal is just another posted entry, so it cancels the original without special handling.
Money is Decimal, rounded half-up to 2 places.
"""
from __future__ import annotations

import csv
import io
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..errors import BusinessRuleError
from ..models import Account, JournalEntry, JournalLine

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def _m(x) -> Decimal:
    return Decimal(str(x or 0)).quantize(CENT, rounding=ROUND_HALF_UP)


def financial_year_start(day: date) -> date:
    return date(day.year if day.month >= 4 else day.year - 1, 4, 1)


def _check_range(from_date: date | None, to_date: date | None) -> None:
    if from_date and to_date and from_date > to_date:
        raise BusinessRuleError("from_date cannot be after to_date")


def activity(db: Session, from_date: date | None = None, to_date: date | None = None) -> dict[str, tuple[Decimal, Decimal]]:
    """{account_code: (total debit, total credit)} of POSTED entries dated within the range (either end may be open)."""
    stmt = (select(JournalLine.account_code, func.sum(JournalLine.debit), func.sum(JournalLine.credit))
            .join(JournalEntry, JournalEntry.entry_id == JournalLine.entry_id).where(JournalEntry.status == "POSTED")
            .group_by(JournalLine.account_code))
    if from_date is not None:
        stmt = stmt.where(JournalEntry.entry_date >= from_date)
    if to_date is not None:
        stmt = stmt.where(JournalEntry.entry_date <= to_date)
    return {code: (_m(d), _m(c)) for code, d, c in db.execute(stmt)}


def _accounts(db: Session) -> list[Account]:
    return list(db.scalars(select(Account).order_by(Account.account_code)))


def verify_not_double_counted(db: Session) -> int:
    """Number of journal lines posted to a GROUP account. Must be 0, otherwise group roll-ups would count them twice."""
    return db.scalar(select(func.count()).select_from(JournalLine).join(Account, Account.account_code == JournalLine.account_code)
                     .where(Account.is_group == "Y")) or 0


# ------------------------------------------------------------------ trial balance
def trial_balance(db: Session, from_date: date | None = None, to_date: date | None = None) -> dict:
    """One row per posting account that has activity. debit/credit = totals in the range; the balance columns net them."""
    _check_range(from_date, to_date)
    totals = activity(db, from_date, to_date)
    rows = []
    for a in _accounts(db):
        if a.is_group == "Y":
            continue  # group accounts only add up their children; listing them as well would count everything twice
        d, c = totals.get(a.account_code, (ZERO, ZERO))
        if d == 0 and c == 0:
            continue
        net = d - c
        rows.append({"account_code": a.account_code, "account_name": a.account_name, "account_type": a.account_type,
                     "debit": d, "credit": c, "debit_balance": net if net > 0 else ZERO, "credit_balance": -net if net < 0 else ZERO})
    td, tc = sum((r["debit"] for r in rows), ZERO), sum((r["credit"] for r in rows), ZERO)
    tdb, tcb = sum((r["debit_balance"] for r in rows), ZERO), sum((r["credit_balance"] for r in rows), ZERO)
    return {"from_date": from_date, "to_date": to_date, "rows": rows, "total_debit": td, "total_credit": tc,
            "total_debit_balance": tdb, "total_credit_balance": tcb, "balanced": td == tc and tdb == tcb,
            "lines_on_group_accounts": verify_not_double_counted(db)}


def trial_balance_csv(report: dict) -> str:
    """account_code,debit,credit: the format `verify_ledgerforge.py trial-balance` reads."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["account_code", "debit", "credit"])
    for r in report["rows"]:
        w.writerow([r["account_code"], f"{r['debit']:.2f}", f"{r['credit']:.2f}"])
    return out.getvalue()


# ------------------------------------------------------------------ account tree with group roll-up
def _tree(accounts: list[Account], amounts: dict[str, Decimal], account_type: str) -> list[dict]:
    """Nodes for one account type. A group's amount is the sum of its children; a posting account's amount is its own."""
    kids: dict[str | None, list[Account]] = {}
    for a in accounts:
        kids.setdefault(a.parent_code, []).append(a)

    def node(a: Account) -> dict:
        if a.is_group == "Y":
            children = [node(k) for k in kids.get(a.account_code, [])]
            return {"account_code": a.account_code, "account_name": a.account_name, "is_group": True, "amount": sum((c["amount"] for c in children), ZERO),
                    "children": children}
        return {"account_code": a.account_code, "account_name": a.account_name, "is_group": False, "amount": amounts.get(a.account_code, ZERO), "children": []}

    def prune(n: dict) -> dict | None:  # hide posting accounts that never had any activity
        n["children"] = [c for c in (prune(c) for c in n["children"]) if c is not None]
        return n if n["is_group"] or n["amount"] != 0 else None

    roots = [a for a in accounts if a.account_type == account_type and (a.parent_code is None or a.parent_code not in {x.account_code for x in accounts})]
    return [n for n in (prune(node(a)) for a in roots) if n is not None]


def _natural(a: Account, d: Decimal, c: Decimal) -> Decimal:
    """Amount in the account type's natural direction: assets and expenses = debit - credit, the others = credit - debit."""
    return d - c if a.account_type in ("ASSET", "EXPENSE") else c - d


def _amounts(db: Session, from_date: date | None, to_date: date | None) -> tuple[list[Account], dict[str, Decimal]]:
    accounts = _accounts(db)
    totals = activity(db, from_date, to_date)
    amounts = {a.account_code: _natural(a, *totals.get(a.account_code, (ZERO, ZERO))) for a in accounts if a.is_group != "Y"}
    return accounts, amounts


# ------------------------------------------------------------------ profit and loss
def profit_and_loss(db: Session, from_date: date | None = None, to_date: date | None = None) -> dict:
    _check_range(from_date, to_date)
    accounts, amounts = _amounts(db, from_date, to_date)
    income, expenses = _tree(accounts, amounts, "INCOME"), _tree(accounts, amounts, "EXPENSE")
    total_income = sum((n["amount"] for n in income), ZERO)
    total_expenses = sum((n["amount"] for n in expenses), ZERO)
    return {"from_date": from_date, "to_date": to_date, "income": income, "total_income": total_income, "expenses": expenses,
            "total_expenses": total_expenses, "net_profit": total_income - total_expenses}


# ------------------------------------------------------------------ balance sheet
def balance_sheet(db: Session, as_of: date | None = None) -> dict:
    """Position on `as_of` (default: everything posted).

    Equity = the equity accounts + profit that has not been moved into equity by a closing entry:
      * earlier_years_profit : profit of financial years before the one `as_of` falls in
      * current_profit       : profit from the start of this financial year up to `as_of`
    Assets = Liabilities + Equity must then hold exactly."""
    accounts, amounts = _amounts(db, None, as_of)  # balances are cumulative: everything up to the date
    assets, liabilities, equity = (_tree(accounts, amounts, t) for t in ("ASSET", "LIABILITY", "EQUITY"))
    total_assets = sum((n["amount"] for n in assets), ZERO)
    total_liabilities = sum((n["amount"] for n in liabilities), ZERO)
    equity_accounts = sum((n["amount"] for n in equity), ZERO)

    all_pl = profit_and_loss(db, None, as_of)["net_profit"]
    if as_of is None:
        latest = db.scalar(select(func.max(JournalEntry.entry_date)).where(JournalEntry.status == "POSTED"))
        fy_start = financial_year_start(latest) if latest else None
    else:
        fy_start = financial_year_start(as_of)
    current = profit_and_loss(db, fy_start, as_of)["net_profit"] if fy_start else ZERO
    earlier = all_pl - current
    total_equity = equity_accounts + earlier + current
    diff = total_assets - (total_liabilities + total_equity)
    return {"as_of": as_of, "financial_year_start": fy_start, "assets": assets, "total_assets": total_assets, "liabilities": liabilities,
            "total_liabilities": total_liabilities, "equity": equity, "equity_accounts": equity_accounts, "earlier_years_profit": earlier,
            "current_profit": current, "total_equity": total_equity, "total_liabilities_and_equity": total_liabilities + total_equity,
            "difference": diff, "balanced": diff == 0}


def flatten(nodes: list[dict], depth: int = 0) -> list[tuple[int, dict]]:
    out = []
    for n in nodes:
        out.append((depth, n))
        out += flatten(n["children"], depth + 1)
    return out
