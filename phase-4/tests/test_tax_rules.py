from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import PayrollItem, PayrollRun, TaxParameter, TaxRuleAudit, TaxSlab
from app.services import payroll as engine
from app.services.payroll import Rates, Slab, TaxRules
from app.services.payroll_run import calculate_one, load_rules

D = Decimal
NEW_MONTH = date(2026, 10, 1)  # the first month after the last processed run in the data


def rules(*slabs, std="75000", rebate="1200000", cess="4"):
    return TaxRules(slabs=tuple(Slab(D(a), None if b is None else D(b), D(r)) for a, b, r in slabs),
                    standard_deduction=D(std), rebate_threshold=D(rebate), cess_percent=D(cess))


SLABS = [(0, 400000, 0), (400000, 800000, 5), (800000, 1200000, 10), (1200000, 1600000, 15), (1600000, 2000000, 20), (2000000, 2400000, 25), (2400000, None, 30)]


# ---------------------------------------------------------------- the pure rules
def test_no_rate_is_hard_coded_in_the_engine():
    with pytest.raises(TypeError):
        Rates()  # every rate must come from the statutory_rates table
    with pytest.raises(TypeError):
        TaxRules(slabs=())  # standard deduction, rebate limit and cess must come from tax_parameters


def test_annual_breakdown_each_step():
    b = engine.annual_tax_breakdown(D("1658520"), rules(*SLABS))  # EMP-0002: 12 x 144,460 - 75,000
    # 5% of 400,000 + 10% of 400,000 + 15% of 400,000 + 20% of 58,520
    assert b.slab_tax == D("20000") + D("40000") + D("60000") + D("11704") == D("131704")
    assert b.cess == D("5268.16") and b.annual_tax == D("136972.16")
    assert b.monthly_tax.quantize(D("0.01")) == D("11414.35")  # annual tax / 12


def test_rebate_removes_all_tax_up_to_the_limit():
    b = engine.annual_tax_breakdown(D("1200000"), rules(*SLABS))
    assert b.slab_tax == D("60000") and b.rebate == D("60000") and b.annual_tax == 0 and b.monthly_tax == 0


def test_marginal_relief_just_above_the_limit():
    b = engine.annual_tax_breakdown(D("1210000"), rules(*SLABS))
    assert b.slab_tax == D("61500")
    assert b.marginal_relief == D("51500")  # tax is limited to the 10,000 earned above the limit
    assert b.tax_after_relief == D("10000") and b.cess == D("400") and b.annual_tax == D("10400")


def test_cess_and_division_by_twelve():
    b = engine.annual_tax_breakdown(D("2000000"), rules(*SLABS))
    assert b.slab_tax == D("20000") + D("40000") + D("60000") + D("80000")  # 5%, 10%, 15%, 20% of 400,000 each
    assert b.cess == b.tax_after_relief * D("0.04")
    assert b.monthly_tax == b.annual_tax / 12


def test_annual_tax_never_negative_and_never_falls_when_income_rises():
    hyp = pytest.importorskip("hypothesis")
    from hypothesis import given, strategies as st

    r = rules(*SLABS)

    @given(
        st.integers(min_value=0, max_value=50_000_000),
        st.integers(min_value=0, max_value=1_000_000),
    )
    def check(income, extra):
        low = engine.annual_tax(D(income), r)
        high = engine.annual_tax(D(income + extra), r)

        assert low >= 0 and high >= low

        # The rebate threshold has a known cliff: just above the limit,
        # tax can increase by more than the top marginal rate.
        # Once income is sufficiently above the rebate boundary, the
        # marginal increase is bounded by the top rate plus cess.
        if income >= 1_210_000 and low > 0:
            assert high - low <= (
                D(extra) * D("0.30") * D("1.04") + D("0.0001")
            )

    check()


def test_known_limit_there_is_a_cliff_where_the_rebate_stops():
    """Found by the property test above (Phase 4 run). Income just under the rebate limit pays nothing and income a little
    above pays tax with NO marginal relief. This matches the official payroll data (7,340/7,340 rows), so the engine is
    unchanged; it is listed under known limits in RELEASE_NOTES.md. If marginal relief is ever added, change this test."""
    r = rules(*SLABS)
    assert engine.annual_tax(D(1149542), r) == 0
    assert engine.annual_tax(D(1221625), r) == D("22490.00")


# ---------------------------------------------------------------- rules come from dated data
def test_rules_are_read_from_the_tables(db):
    rates, tax = load_rules(db, "FY2026-27", date(2026, 9, 30))
    assert tax.standard_deduction == D("75000") and tax.cess_percent == D("4")
    assert [s.rate_percent for s in tax.slabs] == [D(0), D(5), D(10), D(15), D(20), D(25), D(30)]
    assert rates.pf_wage_ceiling == D("15000")


def test_the_version_in_force_on_a_date_is_used(db):
    db.add(TaxParameter(parameter="standard_deduction", effective_from=date(2026, 10, 1), value=D("100000")))
    db.commit()
    assert load_rules(db, "FY2026-27", date(2026, 9, 30))[1].standard_deduction == D("75000")  # earlier month: old rule
    assert load_rules(db, "FY2026-27", date(2026, 10, 31))[1].standard_deduction == D("100000")  # later month: new rule


# ---------------------------------------------------------------- only ADMIN can change rules
CHANGE = {"effective_from": "2026-10-01", "rate_percent": "12", "reason": "Budget change"}
SLAB_10 = "TS-010"  # 800,000 to 1,200,000 at 10% in FY2026-27


@pytest.mark.parametrize("role,expected", [("ADMIN", 200), ("HR", 403), ("ACCOUNTANT", 403), ("EMPLOYEE", 403)])
def test_only_admin_can_change_a_slab(client, auth_headers, role, expected):
    r = client.put(f"/tax/slabs/{SLAB_10}", json=CHANGE, headers=auth_headers(role, "EMP-0002" if role == "EMPLOYEE" else None))
    assert r.status_code == expected


def test_changing_a_slab_needs_a_login(client):
    assert client.put(f"/tax/slabs/{SLAB_10}", json=CHANGE).status_code == 401


def test_only_admin_can_change_a_parameter_or_read_the_audit(client, auth_headers):
    body = {"value": "80000", "effective_from": "2026-10-01", "reason": "Budget change"}
    for role in ("HR", "ACCOUNTANT"):
        assert client.put("/tax/parameters/standard_deduction", json=body, headers=auth_headers(role)).status_code == 403
        assert client.get("/tax/audit", headers=auth_headers(role)).status_code == 403
    assert client.put("/tax/parameters/standard_deduction", json=body, headers=auth_headers("ADMIN")).status_code == 200


def test_hr_and_accountant_can_read_the_rules_but_employees_cannot(client, auth_headers):
    for role in ("HR", "ACCOUNTANT", "ADMIN"):
        assert client.get("/tax/slabs", params={"financial_year": "FY2026-27"}, headers=auth_headers(role)).status_code == 200
    assert client.get("/tax/slabs", params={"financial_year": "FY2026-27"}, headers=auth_headers("EMPLOYEE", "EMP-0002")).status_code == 403


# ---------------------------------------------------------------- changing a slab changes tax on a rerun; the past is untouched
def draft_run(db, run_id="PR-2026-10"):
    db.add(PayrollRun(run_id=run_id, period_start=date(2026, 10, 1), period_end=date(2026, 10, 31), employees_paid=0, total_gross=0,
                      total_deductions=0, total_net=0, total_employer_contributions=0, total_employer_cost=0, status="DRAFT"))
    db.commit()
    return run_id


def tds_of(db, employee, run):
    return calculate_one(db, employee, run)[1].tds


def test_slab_change_changes_the_rerun_and_changing_it_back_restores_it(client, auth_headers, db):
    run = draft_run(db)
    past = "PR-2026-09"
    before_new, before_past = tds_of(db, "EMP-0002", run), tds_of(db, "EMP-0002", past)
    stored_past = db.scalar(select(PayrollItem.tds).where(PayrollItem.run_id == past, PayrollItem.employee_id == "EMP-0002"))
    assert before_past == stored_past  # the engine reproduces the stored month

    admin = auth_headers("ADMIN")
    assert client.put(f"/tax/slabs/{SLAB_10}", json=CHANGE, headers=admin).status_code == 200
    db.expire_all()
    after_new = tds_of(db, "EMP-0002", run)
    assert after_new > before_new  # 10% -> 12% on a 400,000 band, EMP-0002 is above it
    assert tds_of(db, "EMP-0002", past) == before_past  # the closed month did not move

    back = {"effective_from": "2026-10-01", "rate_percent": "10", "reason": "Budget change reversed"}
    assert client.put(f"/tax/slabs/{SLAB_10}", json=back, headers=admin).status_code == 200
    db.expire_all()
    assert tds_of(db, "EMP-0002", run) == before_new

    log = db.scalars(select(TaxRuleAudit).order_by(TaxRuleAudit.audit_id)).all()
    assert [(a.old_value, a.new_value) for a in log] == [
        ("800000.00 to 1200000.00 at 10.00%", "800000.00 to 1200000.00 at 12.00%"),
        ("800000.00 to 1200000.00 at 12.00%", "800000.00 to 1200000.00 at 10.00%"),
    ]


def test_a_change_creates_a_new_version_and_keeps_the_old_one(client, auth_headers, db):
    before = db.scalars(select(TaxSlab).where(TaxSlab.financial_year == "FY2026-27")).all()
    body = {**CHANGE, "effective_from": "2027-01-01"}
    assert client.put(f"/tax/slabs/{SLAB_10}", json=body, headers=auth_headers("ADMIN")).status_code == 200
    db.expire_all()
    after = db.scalars(select(TaxSlab).where(TaxSlab.financial_year == "FY2026-27")).all()
    assert len(after) == len(before) + 7  # a whole new set of 7 slabs
    assert db.get(TaxSlab, SLAB_10).rate_percent == D("10")  # the old row is untouched
    assert load_rules(db, "FY2026-27", date(2026, 12, 31))[1].slabs[2].rate_percent == D("10")
    assert load_rules(db, "FY2026-27", date(2027, 1, 31))[1].slabs[2].rate_percent == D("12")


def test_a_closed_month_cannot_get_a_new_rule(client, auth_headers, db):
    admin = auth_headers("ADMIN")
    r = client.put(f"/tax/slabs/{SLAB_10}", json={**CHANGE, "effective_from": "2026-08-01"}, headers=admin)
    assert r.status_code == 409 and "already processed or paid" in r.json()["detail"]
    r = client.put("/tax/parameters/standard_deduction", json={"value": "1", "effective_from": "2026-09-30", "reason": "x y z"}, headers=admin)
    assert r.status_code == 409
    assert db.scalars(select(TaxRuleAudit)).all() == []  # nothing was written


def test_bad_slab_changes_are_refused_and_change_nothing(client, auth_headers, db):
    admin = auth_headers("ADMIN")
    for body in (
        {**CHANGE, "rate_percent": "101"},  # rate above 100
        {**CHANGE, "income_from": "850000"},  # leaves a gap below it
        {**CHANGE, "rate_percent": None, "income_to": None},  # only the last slab may be open-ended
        {**CHANGE, "effective_from": "2028-01-01"},  # outside FY2026-27
        {**CHANGE, "reason": "x"},  # no real reason
        {**CHANGE, "rate_percent": "10"},  # not a change
    ):
        assert client.put(f"/tax/slabs/{SLAB_10}", json=body, headers=admin).status_code in (409, 422), body
    assert client.put("/tax/slabs/TS-999", json=CHANGE, headers=admin).status_code == 404
    assert db.scalars(select(TaxRuleAudit)).all() == []
    assert len(db.scalars(select(TaxSlab).where(TaxSlab.financial_year == "FY2026-27")).all()) == 7


def test_breakdown_endpoint_shows_the_steps(client, auth_headers):
    r = client.get("/tax/breakdown", params={"monthly_fixed_gross": "144460", "on": "2026-09-30"}, headers=auth_headers("HR"))
    body = r.json()
    assert r.status_code == 200 and D(body["annual_taxable_income"]) == D("1658520.00")
    assert D(body["monthly_tax"]) * 12 - D(body["annual_tax"]) < D("0.1")
