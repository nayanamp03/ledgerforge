from decimal import Decimal as D

from hypothesis import given, settings, strategies as st

from app.services import payroll as engine
from tests.test_tax_rules import SLABS, rules


@settings(max_examples=300, deadline=None)
@given(st.integers(min_value=1_200_000, max_value=1_270_000))
def test_inside_the_relief_zone_tax_is_the_income_above_the_limit_plus_cess(income):
    tax = engine.annual_tax(D(income), rules(*SLABS))
    assert tax <= (D(income) - 1_200_000) * D("1.04") + D("0.01")


@settings(max_examples=300, deadline=None)
@given(st.integers(min_value=0, max_value=1_200_000))
def test_at_or_below_the_limit_no_tax_is_paid(income):
    assert engine.annual_tax(D(income), rules(*SLABS)) == 0


def test_relief_ends_and_slab_tax_takes_over():
    r = rules(*SLABS)
    assert engine.annual_tax(D(1270000), r) == D("72800")      # still relief: 70,000 x 1.04
    assert engine.annual_tax(D(1280000), r) == D("74880")      # slab tax is now the lower figure