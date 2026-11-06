# Task 6: hand count versus program output

Each month was counted from the raw rows of `data/attendance.csv` (shown with
`python -m scripts.hand_count_helper show EMP-XXXX YYYY-MM`). `working_days` was counted from a calendar
(weekdays minus holidays), not from the rows. The program output is `monthly_summary()` (also served at
`GET /employees/{id}/attendance/summary?month=YYYY-MM`). The same numbers are asserted in `tests/test_attendance.py`.

**Rows by status (what was counted from):**

| Employee | Month | Rows | PRESENT | WFH | PAID_LEAVE | ABSENT_LOP | Holidays in month |
|---|---|---|---|---|---|---|---|
| EMP-0041 | 2025-09 | 22 | 21 | 0 | 1 | 0 | none |
| EMP-0144 | 2026-05 | 20 | 16 | 4 | 0 | 0 | 1 May (Labour Day) |
| EMP-0029 | 2025-04 | 20 | 12 | 7 | 0 | 1 | 14 Apr, 18 Apr |

**Comparison:**

| Employee | Month | Item | My hand count | Program output | Match |
|---|---|---|---|---|---|
| EMP-0041 | 2025-09 | working_days | 22 | 22 | yes |
| EMP-0041 | 2025-09 | present_days | 21 | 21 | yes |
| EMP-0041 | 2025-09 | wfh_days | 0 | 0 | yes |
| EMP-0041 | 2025-09 | paid_leave_days | 1 | 1 | yes |
| EMP-0041 | 2025-09 | lop_days | 0 | 0 | yes |
| EMP-0041 | 2025-09 | late_days | 1 | 1 | yes |
| EMP-0041 | 2025-09 | overtime_hours | 6.5 | 6.5 | yes |
| EMP-0041 | 2025-09 | missing_checkout_days | 0 | 0 | yes |
| EMP-0144 | 2026-05 | working_days | 20 | 20 | yes |
| EMP-0144 | 2026-05 | present_days | 20 | 20 | yes |
| EMP-0144 | 2026-05 | wfh_days | 4 | 4 | yes |
| EMP-0144 | 2026-05 | paid_leave_days | 0 | 0 | yes |
| EMP-0144 | 2026-05 | lop_days | 0 | 0 | yes |
| EMP-0144 | 2026-05 | late_days | 2 | 2 | yes |
| EMP-0144 | 2026-05 | overtime_hours | 0 | 0 | yes |
| EMP-0144 | 2026-05 | missing_checkout_days | 1 | 1 | yes |
| EMP-0029 | 2025-04 | working_days | 20 | 20 | yes |
| EMP-0029 | 2025-04 | present_days | 19 | 19 | yes |
| EMP-0029 | 2025-04 | wfh_days | 7 | 7 | yes |
| EMP-0029 | 2025-04 | paid_leave_days | 0 | 0 | yes |
| EMP-0029 | 2025-04 | lop_days | 1 | 1 | yes |
| EMP-0029 | 2025-04 | late_days | 7 | 7 | yes |
| EMP-0029 | 2025-04 | overtime_hours | 0 | 0 | yes |
| EMP-0029 | 2025-04 | missing_checkout_days | 0 | 0 | yes |

All 24 comparisons match. The three months cover a plain month, a missing check-out in a month with a holiday,
and a loss-of-pay day in a month with two holidays.



