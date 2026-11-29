"""A year of a device from its activity journal (activity_journal.py), for the Activities page:
the days of its activities, each on the calendar of the place they were recorded at, the shade
of a day in the calendar by how long its activities took, and the year's totals. Nothing is read
from the device and nothing is written.
Has: nothing of the window."""
from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from openexpress import since_last

# How long the activities of a day take, in seconds, from which on it has the next shade: from
# half an hour, an hour and two hours on. Fixed, so that a day keeps its shade when others come.
SHADES = (30 * 60, 60 * 60, 2 * 60 * 60)


@dataclass(frozen=True)
class Day:
    """A day with an activity."""

    activities: tuple[dict, ...] = field(repr=False)  # in the order they started

    @property
    def totals(self) -> since_last.Totals:
        return since_last.totals(list(self.activities))

    @property
    def shade(self) -> int:
        """1 to 4 by its time (SHADES); never 0, the shade of a day without an activity, also
        when its activities give no time."""
        return 1 + bisect_right(SHADES, self.totals.time)


@dataclass(frozen=True)
class Year:
    """A calendar year of a device."""

    year: int
    days: dict[date, Day]  # those with an activity, in order

    @property
    def totals(self) -> since_last.Totals:
        return since_last.totals([a for day in self.days.values() for a in day.activities])


def day_of(activity: dict) -> date:
    """The day an activity started on, on the calendar of the place it was."""
    return since_last.local_day(activity).date()


def of_activities(activities: Iterable[dict], year: int) -> Year:
    """The year `year` of these activities (lines of the journal)."""
    found: dict[date, list[dict]] = {}
    for a in sorted(activities, key=lambda a: a["start"]):
        day = day_of(a)
        if day.year == year:
            found.setdefault(day, []).append(a)
    return Year(year, {day: Day(tuple(found[day])) for day in sorted(found)})
