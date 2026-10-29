# Why 0.1 + 0.2 is a problem for money (Task 7 "think for yourself")

Computers store float numbers in binary. Numbers like 0.1 and 0.2 have no exact binary form, so tiny errors appear:

```python
>>> 0.1 + 0.2
0.30000000000000004
>>> 0.1 + 0.2 == 0.3
False
>>> round(2.675, 2)      # should be 2.68
2.67
```

In payroll, thousands of such errors can add up to a paise or a rupee that "does not match the books".

`Decimal` stores the digits themselves, so the arithmetic is exact:

```python
>>> from decimal import Decimal
>>> Decimal("0.1") + Decimal("0.2")
Decimal('0.3')
>>> Decimal("0.1") + Decimal("0.2") == Decimal("0.3")
True
>>> Decimal("2.675").quantize(Decimal("0.01"), rounding="ROUND_HALF_UP")
Decimal('2.68')
```

Rule in this project: money is always `Decimal`, built from TEXT (never from a float), and rounded half-up to 2 places
at the end of each payroll rule. See `tests/test_payroll_rules.py::test_why_money_is_decimal_not_float`.
