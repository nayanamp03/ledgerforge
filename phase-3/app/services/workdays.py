"""Working-day rules (Task 6 / LF-06). Pure functions: no database, easy to test.

A working day is Monday to Friday that is not a company holiday.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Holiday


def is_working_day(day: date, holidays: set[date]) -> bool:
    return day.weekday() < 5 and day not in holidays  # Monday=0 ... Friday=4


def count_working_days(start: date, end: date, holidays: set[date]) -> int:
    """Working days from start to end, BOTH ends included. Returns 0 if end is before start."""
    total, day = 0, start
    while day <= end:
        if is_working_day(day, holidays):
            total += 1
        day += timedelta(days=1)
    return total


def load_holidays(db: Session, start: date, end: date) -> set[date]:
    rows = db.scalars(select(Holiday.holiday_date).where(Holiday.holiday_date.between(start, end)))
    return set(rows)