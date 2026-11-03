"""Task 11: vendor bills, approvals, payments and spend reporting."""
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..errors import BusinessRuleError, not_found
from ..models import Expense, Vendor
from .ledger import Line, create_journal_entry

ZERO = Decimal("0.00")
PAYABLE = "2001"
BANK = "1001"
CASH = "1002"
GST_INPUT = "1200"


def money(value) -> Decimal:
    return Decimal(str(value)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def _next_expense_id(db: Session) -> str:
    ids = db.scalars(select(Expense.expense_id)).all()
    number = max(
        (int(value.split("-")[1]) for value in ids if value.startswith("EXP-")),
        default=0,
    ) + 1
    return f"EXP-{number:05d}"


def get_expense(db: Session, expense_id: str) -> Expense:
    expense = db.get(Expense, expense_id)
    if expense is None:
        raise not_found(f"Expense {expense_id}")
    return expense


def detect_duplicate(
    db: Session, *, vendor_id: str, bill_reference: str
) -> Expense | None:
    """Find a likely duplicate using vendor and normalized bill reference."""
    reference = bill_reference.strip().casefold()
    if not reference:
        return None

    for expense in db.scalars(
        select(Expense).where(Expense.vendor_id == vendor_id)
    ):
        if expense.bill_reference.strip().casefold() == reference:
            return expense
    return None


def create_expense(
    db: Session,
    *,
    expense_date: date,
    category_account: str,
    vendor_id: str,
    bill_reference: str,
    description: str,
    amount_excl_gst: Decimal,
    gst_rate_percent: Decimal = ZERO,
    department_id: str | None = None,
    due_date: date,
    submitted_by: str,
) -> Expense:
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise not_found(f"Vendor {vendor_id}")
    if vendor.is_active != "Y":
        raise BusinessRuleError(f"Vendor {vendor_id} is inactive")
    if not bill_reference.strip():
        raise BusinessRuleError("Bill reference is required")
    if not description.strip():
        raise BusinessRuleError("Description is required")
    if detect_duplicate(
        db, vendor_id=vendor_id, bill_reference=bill_reference
    ):
        raise BusinessRuleError(
            "A bill with this vendor and bill reference already exists", 409
        )

    subtotal = money(amount_excl_gst)
    rate = Decimal(str(gst_rate_percent))
    if subtotal <= ZERO:
        raise BusinessRuleError("Bill amount must be greater than zero")
    if rate < ZERO or rate > Decimal("100"):
        raise BusinessRuleError("GST rate must be between 0 and 100")
    if due_date < expense_date:
        raise BusinessRuleError("Due date cannot be before expense date")

    gst = money(subtotal * rate / Decimal("100"))
    expense = Expense(
        expense_id=_next_expense_id(db),
        expense_date=expense_date,
        category_account=category_account,
        vendor_id=vendor_id,
        bill_reference=bill_reference.strip(),
        description=description.strip(),
        department_id=department_id,
        amount_excl_gst=subtotal,
        gst_rate_percent=rate,
        gst_amount=gst,
        total_amount=subtotal + gst,
        due_date=due_date,
        paid_date=None,
        status="SUBMITTED",
        payment_mode=None,
        submitted_by=submitted_by,
        approved_by=None,
        ledger_entry_id=None,
        payment_ledger_entry_id=None,
    )
    db.add(expense)
    db.flush()
    return expense


def approve_expense(
    db: Session, expense_id: str, *, approved_by: str
) -> Expense:
    expense = get_expense(db, expense_id)
    if expense.status != "SUBMITTED":
        raise BusinessRuleError(
            f"Only SUBMITTED bills can be approved (current status: {expense.status})",
            409,
        )
    if expense.submitted_by and expense.submitted_by == approved_by:
        raise BusinessRuleError(
            "The person who submitted a bill cannot approve the same bill", 403
        )

    lines = [
        Line(
            expense.category_account,
            debit=money(expense.amount_excl_gst),
            cost_center=expense.department_id,
            description=f"Expense {expense.bill_reference}",
        )
    ]
    if money(expense.gst_amount) > ZERO:
        lines.append(
            Line(
                GST_INPUT,
                debit=money(expense.gst_amount),
                description=f"GST input {expense.bill_reference}",
            )
        )
    lines.append(
        Line(
            PAYABLE,
            credit=money(expense.total_amount),
            description=f"Payable {expense.bill_reference}",
        )
    )

    entry = create_journal_entry(
        db,
        entry_date=expense.expense_date,
        description=f"Expense bill {expense.bill_reference}",
        lines=lines,
        source_type="EXPENSE",
        source_id=expense.expense_id,
        created_by=approved_by,
    )
    expense.ledger_entry_id = entry.entry_id
    expense.approved_by = approved_by
    expense.status = "APPROVED"
    db.flush()
    return expense


def pay_expense(
    db: Session,
    expense_id: str,
    *,
    paid_date: date,
    payment_mode: str,
    paid_by: str,
) -> Expense:
    expense = get_expense(db, expense_id)
    if expense.status != "APPROVED":
        raise BusinessRuleError(
            f"Only APPROVED bills can be paid (current status: {expense.status})",
            409,
        )
    if expense.ledger_entry_id is None:
        raise BusinessRuleError("Approved bill has no ledger entry", 409)
    if paid_date < expense.expense_date:
        raise BusinessRuleError("Payment date cannot precede the bill date")

    mode = payment_mode.strip().upper()
    if mode in {"CASH", "PETTY_CASH"}:
        cash_account = CASH
        stored_mode = "CASH"
    elif mode in {"BANK", "NEFT", "RTGS", "UPI", "CHEQUE", "CARD"}:
        cash_account = BANK
        stored_mode = mode
    else:
        raise BusinessRuleError(
            "Payment mode must be CASH, BANK, NEFT, RTGS, UPI, CHEQUE or CARD"
        )

    entry = create_journal_entry(
        db,
        entry_date=paid_date,
        description=f"Vendor payment {expense.bill_reference}",
        lines=[
            Line(
                PAYABLE,
                debit=money(expense.total_amount),
                description=f"Clear payable {expense.bill_reference}",
            ),
            Line(
                cash_account,
                credit=money(expense.total_amount),
                description=f"Payment {expense.bill_reference}",
            ),
        ],
        source_type="EXPENSE_PAYMENT",
        source_id=expense.expense_id,
        created_by=paid_by,
    )
    expense.payment_ledger_entry_id = entry.entry_id
    expense.paid_date = paid_date
    expense.payment_mode = stored_mode
    expense.status = "PAID"
    db.flush()
    return expense


def monthly_spend(db: Session) -> list[dict]:
    """Report bill totals by month and vendor, using bill date and total including GST."""
    rows = db.execute(
        select(Expense, Vendor)
        .join(Vendor, Vendor.vendor_id == Expense.vendor_id)
        .order_by(Expense.expense_date, Expense.vendor_id)
    )
    totals = defaultdict(lambda: ZERO)
    for expense, vendor in rows:
        month = expense.expense_date.strftime("%Y-%m")
        totals[(month, vendor.vendor_id, vendor.vendor_name)] += money(
            expense.total_amount
        )

    return [
        {
            "month": month,
            "vendor_id": vendor_id,
            "vendor_name": vendor_name,
            "total_spend": amount.quantize(Decimal("0.01")),
        }
        for (month, vendor_id, vendor_name), amount in sorted(totals.items())
    ]
