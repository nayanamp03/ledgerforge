"""Task 6: working-day rules. Weekends and company holidays are never working days."""
from datetime import date

from app.services.workdays import count_working_days, is_working_day, load_holidays

HOLIDAYS = {date(2026, 9, 14)}  # Ganesh Chaturthi, a Monday


def test_weekends_are_not_working_days():
    assert is_working_day(date(2026, 9, 11), set())  # Friday
    assert not is_working_day(date(2026, 9, 12), set())  # Saturday
    assert not is_working_day(date(2026, 9, 13), set())  # Sunday


def test_a_holiday_is_not_a_working_day():
    assert not is_working_day(date(2026, 9, 14), HOLIDAYS)
    assert is_working_day(date(2026, 9, 14), set())


def test_both_ends_are_included():
    assert count_working_days(date(2026, 9, 7), date(2026, 9, 7), set()) == 1  # one Monday
    assert count_working_days(date(2026, 9, 7), date(2026, 9, 11), set()) == 5  # Mon to Fri


def test_friday_to_tuesday_skips_weekend_and_holiday():
    assert count_working_days(date(2026, 9, 11), date(2026, 9, 15), HOLIDAYS) == 2  # Fri and Tue only


def test_weekend_only_range_is_zero_and_reversed_range_is_zero():
    assert count_working_days(date(2026, 9, 12), date(2026, 9, 13), set()) == 0
    assert count_working_days(date(2026, 9, 15), date(2026, 9, 11), set()) == 0


def test_holidays_come_from_the_database(db):
    found = load_holidays(db, date(2025, 4, 1), date(2025, 4, 30))
    assert found == {date(2025, 4, 14), date(2025, 4, 18)}


def test_a_holiday_on_a_saturday_changes_nothing(db):
    """15 Aug 2026 is a Saturday: it is a holiday AND a weekend, and must not be subtracted twice."""
    holidays = load_holidays(db, date(2026, 8, 1), date(2026, 8, 31))
    assert date(2026, 8, 15) in holidays
    assert count_working_days(date(2026, 8, 1), date(2026, 8, 31), holidays) == 21  # August 2026 has 21 weekdays
