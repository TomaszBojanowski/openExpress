"""A year of a device from its activity journal (activity_journal.py), for the Activities page:
the days of its activities, each on the calendar of the place they were recorded at, the shade
of a day in the calendar by how long its activities took, the year's totals, and what of the
year the journal knows: from which day on, and the days whose activities the device may have
deleted before the journal read them. Nothing is read from the device and nothing is written.
What the journal knows begins with the oldest activity the device held at the first connection
it has. An older one, of a backup, is no part of it: what the device recorded after it and
deleted before that connection, nothing tells. Activities of a clock that was not set are no
part of any year.
Has: nothing of the window."""
from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta

from openexpress import since_last

# How long the activities of a day take, in seconds, from which on it has the next shade: from
# half an hour, an hour and two hours on. Fixed, so that a day keeps its shade when others come.
SHADES = (30 * 60, 60 * 60, 2 * 60 * 60)
# A start before this is of a clock that was not set (that of a device begins at the end of 1989).
CLOCK_SET = int(datetime(2000, 1, 1, tzinfo=UTC).timestamp())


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
class Gap:
    """A span of days, both ends in it, whose activities the device may have deleted before the
    journal read them."""

    first: date
    last: date

    def days(self) -> list[date]:
        return [self.first + timedelta(n) for n in range((self.last - self.first).days + 1)]


@dataclass(frozen=True)
class Year:
    """A calendar year of a device: from the first day the journal knows of it to today, or to
    the end of the year when that is past."""

    year: int
    days: dict[date, Day]  # those with an activity, in order
    first: date
    last: date  # an activity recorded to the east may be of the day after it
    gaps: tuple[Gap, ...] = ()  # those with a day in `unknown`, whole also over the year's end
    unknown: frozenset[date] = frozenset()  # the year's days of the gaps without an activity

    @property
    def since(self) -> date | None:
        """The first day the journal knows of the year; None when it knows the year from its
        first day on."""
        return self.first if self.first != date(self.year, 1, 1) else None

    @property
    def totals(self) -> since_last.Totals:
        return since_last.totals([a for day in self.days.values() for a in day.activities])


def day_of(activity: dict) -> date:
    """The day an activity started on, on the calendar of the place it was."""
    return since_last.local_day(activity).date()


def of_activities(activities: Iterable[dict], year: int) -> Year:
    """The whole year `year` of these activities (lines of the journal)."""
    found: dict[date, list[dict]] = {}
    for a in sorted(activities, key=lambda a: a["start"]):
        day = day_of(a)
        if day.year == year:
            found.setdefault(day, []).append(a)
    return Year(year, {day: Day(tuple(found[day])) for day in sorted(found)},
                first=date(year, 1, 1), last=date(year, 12, 31))


def begins(journal) -> int | None:
    """The start of the oldest activity the device held at the first connection of the journal
    that held any: from there on the journal knows what the device recorded. None without such
    a connection."""
    for line in journal.connections:
        oldest = line["oldest"]
        if oldest is not None and oldest < CLOCK_SET:
            oldest = _oldest_held(journal, line)
        if oldest is not None:
            return oldest
    return None


def _oldest_held(journal, line: dict) -> int | None:
    """The start of the oldest activity with its clock set that the journal read from the device
    by the connection of `line` (whose own oldest is of a clock not set); None without one."""
    at = since_last.timestamp(line["at"])
    if at is None:
        return None

    def read_by_then(activity: dict) -> bool:
        seen = since_last.timestamp(activity.get("seen"))
        return activity["from"] == "device" and seen is not None and seen <= at

    return min((a["start"] for a in journal.activities.values()
                if a["start"] >= CLOCK_SET and read_by_then(a)), default=None)


def _gaps(journal) -> list[Gap]:
    """The whole days of the journal's gaps: between the day of the newest activity known and
    that of the next one (none of a gap without a whole day between)."""
    started = {a["start"]: a for a in journal.activities.values()}

    def day(start: int) -> date:
        # An activity whose line is lost: on this computer's calendar.
        return day_of(started.get(start) or {"start": start})

    return [Gap(day(newest) + timedelta(1), day(oldest) - timedelta(1))
            for newest, oldest in journal.gaps()]


def of_journal(journal, year: int, today: date) -> Year | None:
    """The year `year` of a device (`journal`: its activity journal as read), `today` on this
    computer's calendar; None for a year of which the journal knows nothing."""
    begin = begins(journal)
    if begin is None:
        return None
    known = [a for a in journal.activities.values() if a["start"] >= begin]
    begin_day = min((day_of(a) for a in known), default=day_of({"start": begin}))
    if begin_day.year > year:
        return None
    whole = of_activities(known, year)
    first, last = max(whole.first, begin_day), min(whole.last, today)
    gaps = _gaps(journal)
    unknown = frozenset(d for gap in gaps for d in gap.days()
                        if first <= d <= last and d not in whole.days)
    return replace(whole, first=first, last=last, unknown=unknown,
                   gaps=tuple(gap for gap in gaps if not unknown.isdisjoint(gap.days())))
