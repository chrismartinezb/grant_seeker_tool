"""Decide what a run sends: the monthly digest, or only calls that can't wait for it.

The tool checks every week because calls can open and close between two monthly digests.
"""

from datetime import date, timedelta

from .models import Call

TIME_TO_APPLY = timedelta(days=21)  # what a small team needs to prepare an application


def digest_is_due(last: date | None, today: date) -> bool:
    """Tell whether the monthly digest is due.

    It is at the first run of each month, so a failed run is made up a
    week later.
    """
    return last is None or (last.year, last.month) != (today.year, today.month)


def next_digest(today: date) -> date:
    """Return the first weekly run of next month.

    That is its first day that falls on today's weekday.
    """
    day = today
    while day.month == today.month:
        day += timedelta(days=7)
    return day


def weeks_covered(last: date | None, today: date) -> int:
    """Return how many weekly checks a digest stands for."""
    return min(5, max(1, (today - last).days // 7)) if last else 1


def cannot_wait(call: Call, today: date) -> bool:
    """Tell whether a call closes too soon for the next digest.

    Deadlines given only as text can't be compared, and are often short.
    """
    return call.closes is None or call.closes < next_digest(today) + TIME_TO_APPLY
