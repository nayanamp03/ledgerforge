"""Task 5: effective-dated pay, boundary dates and revisions."""
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal

import pytest
from sqlalchemy import select

from app.models import SalaryRevision, SalaryStructure
from app.services.salary import find_salary_date_problems, split_monthly


@pytest.fixture(autouse=True)
def authenticate_as_hr(client, auth_headers):
    client.headers.update(auth_headers("HR"))


def money(x) -> Decimal:
    return Decimal(str(x))


def gross_of(annual) -> Decimal:
    """Monthly gross for an annual figure: annual / 12, rounded to whole rupees (half-even, as in the dataset)."""
    return (Decimal(str(annual)) / 12).quantize(Decimal(1), rounding=ROUND_HALF_EVEN)


def three_employees_with_raises(db):
    """3 employees (first three in id order) that have at least one non-joining revision."""
    seen, out = set(), []
    for r in db.scalars(select(SalaryRevision).where(SalaryRevision.revision_reason != "Joining").order_by(SalaryRevision.employee_id, SalaryRevision.effective_from)):
        if r.employee_id not in seen:
            seen.add(r.employee_id)
            out.append(r)
        if len(out) == 3:
            return out

# ------------------------------------------------------------------ the pure rules
def test_split_monthly_known_example():
    parts = split_monthly(Decimal("240480"))  # EMP-0001's joining pay in the dataset
    assert parts == {"BASIC": 8016, "HRA": 4008, "CONV": 1600, "MED": 1250, "SPECIAL": 5166}


def test_split_monthly_low_pay_rule():
    parts = split_monthly(Decimal("202836"))  # gross 16,903 < 20,000: conveyance 800, medical nil
    assert parts["CONV"] == 800 and parts["MED"] == 0
    assert sum(parts.values()) == Decimal("16903")


def test_split_monthly_reproduces_every_revision_in_the_dataset(db):
    """All 2,459 revisions: our rules give exactly the component rows stored in salary_structures."""
    stored = {}
    for s in db.scalars(select(SalaryStructure)):
        stored.setdefault(s.revision_id, {})[s.component_id] = s.monthly_amount
    revisions = db.scalars(select(SalaryRevision)).all()
    assert len(revisions) == 2459
    wrong = [r.revision_id for r in revisions if split_monthly(r.new_annual_fixed) != stored[r.revision_id]]
    assert wrong == []


def test_money_is_decimal(db):
    row = db.scalars(select(SalaryStructure)).first()
    assert isinstance(row.monthly_amount, Decimal)
    assert isinstance(split_monthly(Decimal("500000"))["BASIC"], Decimal)


# ------------------------------------------------------------------ dates and boundaries
def test_no_gaps_or_overlaps_anywhere_in_the_dataset(db):
    assert find_salary_date_problems(db) == []


def test_pay_on_the_day_before_and_the_day_of_a_raise(client, db):
    """A raise effective on D: pay on D-1 is the OLD pay, pay on D is the NEW pay. Three employees."""
    for rev in three_employees_with_raises(db):
        day_before = (rev.effective_from - timedelta(days=1)).isoformat()
        old = client.get(f"/employees/{rev.employee_id}/salary", params={"on": day_before}).json()
        new = client.get(f"/employees/{rev.employee_id}/salary", params={"on": rev.effective_from.isoformat()}).json()
        assert money(old["monthly_gross"]) == gross_of(rev.previous_annual_fixed), rev.revision_id
        assert money(new["monthly_gross"]) == gross_of(rev.new_annual_fixed), rev.revision_id
        assert old["revision_id"] != new["revision_id"] and new["revision_id"] == rev.revision_id
        assert old["effective_to"] == day_before and new["effective_from"] == rev.effective_from.isoformat()


def test_first_and_last_day_of_a_period(client):
    # EMP-0002: joined 2012-01-31, first raise effective 2020-04-01
    first = client.get("/employees/EMP-0002/salary", params={"on": "2012-01-31"})
    assert first.status_code == 200 and first.json()["revision_id"] == "SR-00002"
    assert client.get("/employees/EMP-0002/salary", params={"on": "2012-01-30"}).status_code == 404  # one day before joining
    last = client.get("/employees/EMP-0002/salary", params={"on": "2020-03-31"}).json()
    assert last["revision_id"] == "SR-00002" and last["effective_to"] == "2020-03-31"
    assert client.get("/employees/EMP-0002/salary", params={"on": "2020-04-01"}).json()["revision_id"] == "SR-00003"


def test_current_structure_and_components(client):
    r = client.get("/employees/EMP-0002/salary").json()
    ids = [c["component_id"] for c in r["components"]]
    assert ids == ["BASIC", "HRA", "CONV", "MED", "SPECIAL"]
    assert sum(money(c["monthly_amount"]) for c in r["components"]) == money(r["monthly_gross"])
    assert r["effective_to"] is None


def test_unknown_employee_and_date_after_leaving(client, db):
    assert client.get("/employees/EMP-9999/salary").status_code == 404
    leaver = db.scalars(select(SalaryRevision).where(SalaryRevision.employee_id == "EMP-0001")).first()
    assert client.get("/employees/EMP-0001/salary", params={"on": "2020-01-24"}).status_code == 200  # exit day
    assert client.get("/employees/EMP-0001/salary", params={"on": "2020-01-25"}).status_code == 404  # day after exit
    assert leaver is not None


def test_revision_history_lists_each_change_with_reason(client):
    hist = client.get("/employees/EMP-0002/salary/revisions").json()
    assert hist[0]["revision_reason"] == "Joining" and hist[0]["previous_annual_fixed"] is None
    assert [h["effective_from"] for h in hist] == sorted(h["effective_from"] for h in hist)
    assert hist[1]["revision_reason"] == "Annual Increment" and hist[1]["pct_change"] == "3.3"
    assert all(h["revision_reason"] for h in hist)


# ------------------------------------------------------------------ revise_salary
def current_annual(client, emp):
    """Current annual pay. The dataset's annual figures are whole multiples of 12, so monthly x 12 is exact here."""
    return money(client.get(f"/employees/{emp}/salary").json()["monthly_gross"]) * 12


def test_revise_salary_closes_old_rows_and_opens_new_ones(client, db):
    before = current_annual(client, "EMP-0002")
    new_pay = int(before * Decimal("1.10"))
    r = client.post("/employees/EMP-0002/salary/revisions", json={"effective_from": "2027-01-01", "new_annual_fixed": new_pay, "reason": "Annual Increment", "approved_by": "U-0001"})
    assert r.status_code == 201, r.text
    # 31 Dec: old pay.  1 Jan: new pay.  (the exact question from the task)
    assert current_annual(client, "EMP-0002") == before  # "today" is still the old pay
    dec31 = client.get("/employees/EMP-0002/salary", params={"on": "2026-12-31"}).json()
    jan1 = client.get("/employees/EMP-0002/salary", params={"on": "2027-01-01"}).json()
    assert money(dec31["monthly_gross"]) == gross_of(before) and money(jan1["monthly_gross"]) == gross_of(new_pay)
    assert dec31["effective_to"] == "2026-12-31" and jan1["effective_from"] == "2027-01-01" and jan1["effective_to"] is None
    assert find_salary_date_problems(db) == []  # still no gap or overlap
    hist = client.get("/employees/EMP-0002/salary/revisions").json()
    assert hist[-1]["revision_reason"] == "Annual Increment" and hist[-1]["pct_change"] == "10.0"


def test_large_raise_is_flagged(client):
    before = current_annual(client, "EMP-0002")
    r = client.post("/employees/EMP-0002/salary/revisions", json={"effective_from": "2027-04-01", "new_annual_fixed": int(before * Decimal("1.25")), "reason": "Promotion"})
    assert r.status_code == 201 and r.json()["revision"]["large_raise"] is True
    assert client.get("/employees/EMP-0002/salary/revisions").json()[1]["large_raise"] is False


@pytest.mark.parametrize(
    "body, status",
    [
        ({"effective_from": "2020-01-01", "new_annual_fixed": 2000000, "reason": "Annual Increment"}, 409),  # backdated
        ({"effective_from": "2027-01-01", "new_annual_fixed": -5, "reason": "Annual Increment"}, 422),
        ({"effective_from": "2027-01-01", "new_annual_fixed": 2000000, "reason": "Because I said so"}, 422),
        ({"effective_from": "2027-01-01", "new_annual_fixed": 2000000, "reason": "Joining"}, 409),  # already has joining pay
        ({"effective_from": "2027-01-01", "new_annual_fixed": 12000, "reason": "Market Correction"}, 422),  # too low for fixed allowances
        ({"effective_from": "2027-01-01", "new_annual_fixed": 2000000, "reason": "Promotion", "role_id_after": "R999"}, 422),
        ({"effective_from": "2027-01-01", "new_annual_fixed": 2000000, "reason": "Promotion", "surprise": 1}, 422),
    ],
)
def test_revise_salary_rejects_bad_requests_and_changes_nothing(client, db, body, status):
    rows_before = db.scalars(select(SalaryStructure).where(SalaryStructure.employee_id == "EMP-0002")).all()
    snapshot = sorted((r.structure_id, r.effective_to) for r in rows_before)
    assert client.post("/employees/EMP-0002/salary/revisions", json=body).status_code == status
    db.expire_all()
    after = sorted((r.structure_id, r.effective_to) for r in db.scalars(select(SalaryStructure).where(SalaryStructure.employee_id == "EMP-0002")))
    assert after == snapshot  # all or nothing


def test_revise_unknown_employee_is_404_and_same_pay_is_422(client):
    body = {"effective_from": "2027-01-01", "new_annual_fixed": 2000000, "reason": "Annual Increment"}
    assert client.post("/employees/EMP-9999/salary/revisions", json=body).status_code == 404
    same = {**body, "new_annual_fixed": int(current_annual(client, "EMP-0002"))}
    assert client.post("/employees/EMP-0002/salary/revisions", json=same).status_code == 422


def test_cannot_revise_pay_of_someone_who_left(client):
    body = {"effective_from": "2027-01-01", "new_annual_fixed": 2000000, "reason": "Annual Increment"}
    assert client.post("/employees/EMP-0001/salary/revisions", json=body).status_code == 409


def test_new_joiner_gets_joining_pay_then_a_raise(client, db):
    emp = client.post("/employees", json={"first_name": "Asha", "last_name": "Menon", "work_email": "asha.menon@znova-demo.example",
                                          "hire_date": "2026-10-01", "department_id": "D01", "role_id": "R002"}).json()["employee_id"]
    base = f"/employees/{emp}/salary/revisions"
    assert client.post(base, json={"effective_from": "2027-04-01", "new_annual_fixed": 500000, "reason": "Annual Increment"}).status_code == 409  # no joining pay yet
    assert client.post(base, json={"effective_from": "2026-09-01", "new_annual_fixed": 500000, "reason": "Joining"}).status_code == 409  # before hire date
    assert client.post(base, json={"effective_from": "2026-10-01", "new_annual_fixed": 500000, "reason": "Joining"}).status_code == 201
    assert client.post(base, json={"effective_from": "2027-04-01", "new_annual_fixed": 550000, "reason": "Annual Increment"}).status_code == 201
    assert money(client.get(f"/employees/{emp}/salary", params={"on": "2027-03-31"}).json()["monthly_gross"]) == gross_of(500000)
    assert money(client.get(f"/employees/{emp}/salary", params={"on": "2027-04-01"}).json()["monthly_gross"]) == gross_of(550000)
    assert find_salary_date_problems(db) == []


def test_leaving_closes_the_open_pay_rows(client):
    assert client.delete("/employees/EMP-0002", params={"exit_date": "2026-10-20"}).status_code == 200
    assert client.get("/employees/EMP-0002/salary", params={"on": "2026-10-20"}).status_code == 200
    assert client.get("/employees/EMP-0002/salary", params={"on": "2026-10-21"}).status_code == 404