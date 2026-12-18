"""Programme rules that limit actions, with where each comes from.

The reschedule rules come from FAQ F017 (updated 2026-09-01). It replaces F002
(2025-08-10), which said 24 hours and 2 a month.
"""

from datetime import date, datetime, time, timedelta

from .clock import IST

RESCHEDULE_NOTICE = timedelta(hours=12)   # F017: "at least 12 hours' notice"
RESCHEDULES_PER_MONTH = 3                 # F017: "up to 3 sessions a month" per student
WINTER_BREAK = ((12, 30), (1, 3))         # F016: "no sessions from 30 December to 3 January"
# No policy is given for the time of day. Existing sessions start between 16:00
# and 19:00 IST. We refuse obviously unreasonable times for a teenager's session.
EARLIEST_START = time(8, 0)
LATEST_START = time(21, 0)


def in_winter_break(moment: datetime) -> bool:
    day = moment.astimezone(IST).date()
    (start_m, start_d), (end_m, end_d) = WINTER_BREAK
    return day >= date(day.year, start_m, start_d) or day <= date(day.year, end_m, end_d)


def within_session_hours(moment: datetime) -> bool:
    local = moment.astimezone(IST).time()
    return EARLIEST_START <= local <= LATEST_START


def overlaps(start_a: datetime, minutes_a: int, start_b: datetime, minutes_b: int) -> bool:
    return start_a < start_b + timedelta(minutes=minutes_b) and start_b < start_a + timedelta(minutes=minutes_a)
