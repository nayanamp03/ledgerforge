from fastapi import APIRouter, Depends, Response
from ..pagination import PageParams, page_params, paginate_select
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Expense, Vendor
from ..schemas import (
    ExpenseCreate,
    ExpenseOut,
    ExpensePayment,
    MonthlyExpenseSpend,
)
from ..security import Caller, require_finance
from ..services.expenses import (
    approve_expense,
    create_expense,
    monthly_spend,
    pay_expense,
)

router = APIRouter(
    tags=["expenses"],
    dependencies=[Depends(require_finance)],
)


def committed(db: Session, work):
    try:
        result = work()
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


@router.get("/vendors")
def list_vendors(response: Response, p: PageParams = Depends(page_params), db: Session = Depends(get_db)):
    return paginate_select(db, select(Vendor).order_by(Vendor.vendor_name, Vendor.vendor_id), p, response)


@router.get("/expenses", response_model=list[ExpenseOut])
def list_expenses(response: Response, p: PageParams = Depends(page_params), db: Session = Depends(get_db)):
    return paginate_select(db, select(Expense).order_by(Expense.expense_date.desc(), Expense.expense_id), p, response)


@router.post("/expenses", response_model=ExpenseOut, status_code=201)
def submit_expense(
    payload: ExpenseCreate,
    caller: Caller = Depends(require_finance),
    db: Session = Depends(get_db),
):
    return committed(
        db,
        lambda: create_expense(
            db,
            **payload.model_dump(),
            submitted_by=caller.employee_id or caller.role,
        ),
    )


@router.post("/expenses/{expense_id}/approve", response_model=ExpenseOut)
def approve_bill(
    expense_id: str,
    caller: Caller = Depends(require_finance),
    db: Session = Depends(get_db),
):
    return committed(
        db,
        lambda: approve_expense(
            db,
            expense_id,
            approved_by=caller.employee_id or caller.role,
        ),
    )


@router.post("/expenses/{expense_id}/payments", response_model=ExpenseOut)
def pay_bill(
    expense_id: str,
    payload: ExpensePayment,
    caller: Caller = Depends(require_finance),
    db: Session = Depends(get_db),
):
    return committed(
        db,
        lambda: pay_expense(
            db,
            expense_id,
            **payload.model_dump(),
            paid_by=caller.employee_id or caller.role,
        ),
    )


@router.get(
    "/reports/expenses/monthly",
    response_model=list[MonthlyExpenseSpend],
)
def get_monthly_expense_spend(db: Session = Depends(get_db)):
    return monthly_spend(db)

