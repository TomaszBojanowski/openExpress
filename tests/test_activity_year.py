"""The year of a device from its activity journal (activity_year.py): its days, each on the
calendar of the place its activities were recorded at, the shade of a day by how long its
activities took, the totals, from which day on the journal knows it, and the days it does not
know. Made-up journals only."""

import time
from datetime import UTC, date, datetime, timedelta

import pytest
from fakes import journal_activity as activity
from fakes import journal_connection as connection
from fakes import journal_of, journal_time

from openexpress import activity_year, since_last

HOUR = 3600
WARSAW, TOKYO, HONOLULU = 2 * HOUR, 9 * HOUR, -10 * HOUR  # seconds from UTC, in the summer


@pytest.fixture(autouse=True)
def in_warsaw(monkeypatch):
    """Local time as this computer's in Poland, with its change of the clocks."""
    monkeypatch.setenv("TZ", "Europe/Warsaw")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def names(day: activity_year.Day) -> list[str]:
    return [a["file"]["name"] for a in day.activities]


# --- the days --------------------------------------------------------------------------------

def test_the_days_of_a_year_in_order_each_with_its_activities_in_order():
    year = activity_year.of_activities(
        [activity("evening.fit", datetime(2026, 6, 14, 18, 0)),
         activity("march.fit", datetime(2026, 3, 2, 7, 0)),
         activity("morning.fit", datetime(2026, 6, 14, 6, 30))], 2026)
    assert year.year == 2026
    assert list(year.days) == [date(2026, 3, 2), date(2026, 6, 14)]
    assert names(year.days[date(2026, 6, 14)]) == ["morning.fit", "evening.fit"]


def test_the_day_is_that_of_the_place_not_of_this_computer():
    """22:30 in Poland is the next morning in Japan; early morning in Poland is the evening
    before in Hawaii: the day is the one on the watch."""
    at = datetime(2026, 8, 10, 20, 30, tzinfo=UTC)
    year = activity_year.of_activities(
        [activity("home.fit", at, utc_offset=WARSAW),
         activity("tokyo.fit", at, utc_offset=TOKYO),
         activity("hawaii.fit", at.replace(hour=3), utc_offset=HONOLULU),
         activity("no-zone.fit", at.replace(hour=22, minute=30))], 2026)
    assert {d: names(day) for d, day in year.days.items()} == {
        date(2026, 8, 9): ["hawaii.fit"],
        date(2026, 8, 10): ["home.fit"],
        date(2026, 8, 11): ["tokyo.fit", "no-zone.fit"]}  # without its zone: this computer's


def test_the_year_ends_on_the_calendar_of_the_place():
    """The last evening of 2026 in Poland is the first of January in Japan."""
    at = datetime(2026, 12, 31, 20, 0, tzinfo=UTC)
    found = [activity("home.fit", at, utc_offset=HOUR),
             activity("tokyo.fit", at, utc_offset=TOKYO),
             activity("january.fit", datetime(2027, 1, 1, 0, 10)),
             activity("december.fit", datetime(2026, 12, 31, 23, 50)),
             activity("year-before.fit", datetime(2025, 12, 31, 12, 0))]
    in_2026 = activity_year.of_activities(found, 2026)
    in_2027 = activity_year.of_activities(found, 2027)
    assert {d: names(day) for d, day in in_2026.days.items()} == {
        date(2026, 12, 31): ["home.fit", "december.fit"]}
    assert {d: names(day) for d, day in in_2027.days.items()} == {
        date(2027, 1, 1): ["tokyo.fit", "january.fit"]}


def test_the_days_on_which_the_clocks_change():
    year = activity_year.of_activities(
        [activity("spring.fit", datetime(2026, 3, 29, 23, 30)),
         activity("autumn.fit", datetime(2026, 10, 25, 0, 30)),
         activity("autumn-evening.fit", datetime(2026, 10, 25, 23, 30))], 2026)
    assert {d: len(day.activities) for d, day in year.days.items()} == {
        date(2026, 3, 29): 1, date(2026, 10, 25): 2}


def test_a_year_without_an_activity():
    year = activity_year.of_activities([activity("a.fit", datetime(2025, 5, 1, 8, 0))], 2026)
    assert year.days == {}
    assert year.totals == since_last.Totals(0, 0, 0, 0)


# --- the shade of a day ------------------------------------------------------------------------

@pytest.mark.parametrize(("seconds", "shade"), [
    (0, 1), (1, 1), (29 * 60 + 59, 1),
    (30 * 60, 2), (59 * 60 + 59, 2),
    (HOUR, 3), (2 * HOUR - 1, 3),
    (2 * HOUR, 4), (9 * HOUR, 4),
])
def test_the_shade_of_a_day_by_its_time(seconds, shade):
    day = datetime(2026, 6, 14, 8, 0)
    year = activity_year.of_activities([activity("a.fit", day, timer_time=seconds)], 2026)
    assert year.days[day.date()].shade == shade


def test_the_activities_of_a_day_count_together():
    """Two of 20 minutes: the shade of 40 minutes."""
    year = activity_year.of_activities(
        [activity("a.fit", datetime(2026, 6, 14, 8, 0), timer_time=1200),
         activity("b.fit", datetime(2026, 6, 14, 18, 0), timer_time=1200)], 2026)
    day = year.days[date(2026, 6, 14)]
    assert (day.totals.time, day.shade) == (2400, 2)


def test_the_time_of_the_timer_else_the_elapsed_one_else_none():
    """A day with an activity always has a shade, also when its file gives no time."""
    year = activity_year.of_activities(
        [activity("timer.fit", datetime(2026, 6, 1, 8, 0), timer_time=600, elapsed_time=9000),
         activity("elapsed.fit", datetime(2026, 6, 2, 8, 0), timer_time=None,
                  elapsed_time=2 * HOUR),
         activity("none.fit", datetime(2026, 6, 3, 8, 0), timer_time=None,
                  elapsed_time=None)], 2026)
    assert [(day.totals.time, day.shade) for day in year.days.values()] == [
        (600, 1), (2 * HOUR, 4), (0, 1)]


# --- the totals --------------------------------------------------------------------------------

def test_the_totals_are_of_the_year_alone():
    year = activity_year.of_activities(
        [activity("a.fit", datetime(2026, 1, 1, 8, 0), distance=12_345, ascent=210),
         activity("b.fit", datetime(2026, 11, 23, 8, 0), distance=None, ascent=None,
                  timer_time=1800),
         activity("c.fit", datetime(2025, 12, 31, 8, 0), distance=99_000, ascent=900)], 2026)
    assert year.totals == since_last.Totals(distance=12_345, time=5400, ascent=210, count=2)


def test_what_a_day_holds_is_not_written_out():
    """Its activities stay out of its repr, which a failed test or a log line would print."""
    year = activity_year.of_activities([activity("a.fit", datetime(2026, 5, 1, 8, 0))], 2026)
    assert "a.fit" not in repr(year)


# --- from when on the journal knows -------------------------------------------------------------

UNSET = datetime(1989, 12, 31, 0, 12, tzinfo=UTC)  # where a watch's clock starts, never set
TODAY = date(2026, 11, 26)
AT = datetime(2026, 11, 26, 12, 0)  # the connection of TODAY
JULY = datetime(2026, 7, 4, 8, 0)
NOVEMBER = datetime(2026, 11, 23, 18, 0)


def start(when: datetime) -> int:
    return int(when.timestamp())


def held(when: datetime, conn: str, oldest: datetime, newest: datetime) -> dict:
    """The line of a connection at which the device held activities from `oldest` to `newest`."""
    return connection(when, conn, start(oldest), start(newest))


def days(first: date, last: date) -> set[date]:
    return {first + timedelta(n) for n in range((last - first).days + 1)}


def test_a_backup_older_than_the_device_reaches_is_not_where_the_range_begins():
    """A backup up to December and a device whose oldest is of the July after: nothing tells
    what the device recorded between, and no connection was there to find a gap. The range
    begins with the device's oldest; the backup's are not of it."""
    journal = journal_of(
        [activity("autumn.fit", datetime(2025, 9, 1, 8, 0), **{"from": "backup"}),
         activity("december.fit", datetime(2025, 12, 20, 8, 0), **{"from": "backup"}),
         activity("july.fit", JULY), activity("november.fit", NOVEMBER)],
        [held(AT, "now", JULY, NOVEMBER)])
    assert (journal.oldest(), journal.gaps()) == (start(datetime(2025, 9, 1, 8, 0)), [])
    year = activity_year.of_journal(journal, 2026, TODAY)
    assert (year.first, year.last, year.since) == (JULY.date(), TODAY, JULY.date())
    assert list(year.days) == [JULY.date(), NOVEMBER.date()]
    assert (year.totals.count, year.gaps, year.unknown) == (2, (), frozenset())
    assert activity_year.of_journal(journal, 2025, TODAY) is None


def test_a_backup_of_the_same_year_before_the_range_is_not_counted():
    journal = journal_of(
        [activity("may.fit", datetime(2026, 5, 1, 8, 0), **{"from": "backup"}),
         activity("july.fit", JULY), activity("november.fit", NOVEMBER)],
        [held(AT, "now", JULY, NOVEMBER)])
    year = activity_year.of_journal(journal, 2026, TODAY)
    assert (year.since, list(year.days)) == (JULY.date(), [JULY.date(), NOVEMBER.date()])


def test_a_backup_within_the_range_counts():
    """The file is gone from the device, the journal read it from a backup."""
    august = datetime(2026, 8, 10, 8, 0)
    journal = journal_of(
        [activity("july.fit", JULY), activity("november.fit", NOVEMBER),
         activity("august.fit", august, **{"from": "backup"})],
        [held(AT, "now", JULY, NOVEMBER)])
    year = activity_year.of_journal(journal, 2026, TODAY)
    assert list(year.days) == [JULY.date(), august.date(), NOVEMBER.date()]


def test_a_start_of_a_clock_not_set_is_not_where_the_range_begins():
    """A file of a device whose clock was not set is of 1989: the line of its connection says
    so too. The range begins with its oldest of a set clock."""
    march = datetime(2026, 3, 14, 9, 0)
    journal = journal_of(
        [activity("unset.fit", UNSET), activity("march.fit", march),
         activity("november.fit", NOVEMBER)],
        [held(AT, "now", UNSET, NOVEMBER)])
    assert journal.oldest() == start(UNSET)
    year = activity_year.of_journal(journal, 2026, TODAY)
    assert (year.since, list(year.days)) == (march.date(), [march.date(), NOVEMBER.date()])
    assert (year.totals.count, year.unknown) == (2, frozenset())
    assert activity_year.of_journal(journal, 2025, TODAY) is None


def test_a_clock_not_set_and_a_backup_the_range_begins_with_the_device_s():
    """Of those with a set clock, what the device held at the connection: not a backup's, not
    one read at a later connection."""
    march = datetime(2026, 3, 14, 9, 0)
    first = datetime(2026, 5, 2, 12, 0)
    seen = {"seen": journal_time(first)}
    journal = journal_of(
        [activity("autumn.fit", datetime(2025, 9, 1, 8, 0), **seen, **{"from": "backup"}),
         activity("unset.fit", UNSET, **seen), activity("march.fit", march, **seen),
         activity("restored.fit", datetime(2026, 2, 1, 8, 0), seen=journal_time(AT)),
         activity("november.fit", NOVEMBER, seen=journal_time(AT))],
        [held(first, "a", UNSET, march), held(AT, "now", UNSET, NOVEMBER)])
    assert activity_year.of_journal(journal, 2026, TODAY).since == march.date()


def test_only_a_clock_not_set_at_the_first_connection_the_next_one_tells():
    """Nothing is missing between 1989 and the first activity of a set clock."""
    first = datetime(2026, 5, 2, 12, 0)
    journal = journal_of(
        [activity("unset.fit", UNSET, seen=journal_time(first)),
         activity("july.fit", JULY, seen=journal_time(AT)),
         activity("november.fit", NOVEMBER, seen=journal_time(AT))],
        [held(first, "a", UNSET, UNSET), held(AT, "now", JULY, NOVEMBER)])
    assert journal.gaps() == [(start(UNSET), start(JULY))]
    year = activity_year.of_journal(journal, 2026, TODAY)
    assert (year.since, year.gaps, year.unknown) == (JULY.date(), (), frozenset())


def test_what_a_reading_cut_short_found_older_than_the_first_connection_s_is_not_of_the_range():
    """Read before the device deleted it, with no line of its connection: nothing tells what
    was between it and what the first line has."""
    journal = journal_of(
        [activity("may.fit", datetime(2026, 5, 1, 8, 0)), activity("july.fit", JULY),
         activity("november.fit", NOVEMBER)],
        [held(AT, "now", JULY, NOVEMBER)])
    assert activity_year.of_journal(journal, 2026, TODAY).since == JULY.date()


def test_without_a_connection_that_held_an_activity_there_is_no_year():
    found = [activity("july.fit", JULY)]
    assert activity_year.of_journal(journal_of(found, []), 2026, TODAY) is None
    none_held = journal_of(found, [connection(AT, "now")])
    assert activity_year.of_journal(none_held, 2026, TODAY) is None


def test_a_device_without_activities_at_first_begins_with_its_first():
    journal = journal_of([activity("july.fit", JULY)],
                         [connection(datetime(2026, 2, 1, 12, 0), "a"),
                          held(AT, "now", JULY, JULY)])
    assert activity_year.of_journal(journal, 2026, TODAY).since == JULY.date()


@pytest.mark.parametrize(("oldest", "since"), [
    (datetime(2024, 11, 3, 8, 0), None),
    (datetime(2025, 12, 31, 23, 50), None),
    (datetime(2026, 1, 1, 0, 10), None),  # the year's first day is in the range
    (datetime(2026, 1, 2, 8, 0), date(2026, 1, 2)),
])
def test_since_when_the_year_is_known(oldest, since):
    journal = journal_of([activity("oldest.fit", oldest), activity("november.fit", NOVEMBER)],
                         [held(AT, "now", oldest, NOVEMBER)])
    year = activity_year.of_journal(journal, 2026, TODAY)
    assert (year.since, year.first) == (since, since or date(2026, 1, 1))


def test_the_range_begins_on_the_day_of_the_place():
    """The oldest by the clock is of 31 December in Hawaii, the next one, an hour later, of
    the first of January in Japan."""
    hawaii = datetime(2026, 1, 1, 2, 0, tzinfo=UTC)
    journal = journal_of([activity("hawaii.fit", hawaii, utc_offset=HONOLULU),
                          activity("tokyo.fit", hawaii + timedelta(hours=1), utc_offset=TOKYO)],
                         [held(AT, "now", hawaii, hawaii + timedelta(hours=1))])
    assert list(activity_year.of_journal(journal, 2025, TODAY).days) == [date(2025, 12, 31)]
    year = activity_year.of_journal(journal, 2026, TODAY)
    assert (year.since, list(year.days)) == (None, [date(2026, 1, 1)])


def test_the_first_day_is_the_earliest_on_the_calendar_of_the_place():
    """An activity an hour after the oldest, but of the day before where it was."""
    tokyo = datetime(2026, 7, 4, 3, 0, tzinfo=UTC)
    journal = journal_of([activity("tokyo.fit", tokyo, utc_offset=TOKYO),
                          activity("hawaii.fit", tokyo + timedelta(hours=1),
                                   utc_offset=HONOLULU)],
                         [held(AT, "now", tokyo, tokyo + timedelta(hours=1))])
    assert activity_year.of_journal(journal, 2026, TODAY).since == date(2026, 7, 3)


# --- the last day ------------------------------------------------------------------------------

def a_year(*more: dict):
    oldest = datetime(2025, 3, 1, 8, 0)
    return journal_of([activity("oldest.fit", oldest), activity("november.fit", NOVEMBER), *more],
                      [held(AT, "now", oldest, NOVEMBER)])


def test_the_last_day_is_today_of_a_year_gone_by_its_last():
    assert activity_year.of_journal(a_year(), 2026, TODAY).last == TODAY
    year = activity_year.of_journal(a_year(), 2025, TODAY)
    assert (year.first, year.last, year.since) == (
        date(2025, 3, 1), date(2025, 12, 31), date(2025, 3, 1))


def test_an_activity_of_tomorrow_on_this_computer_s_calendar_has_its_day():
    """Recorded in Japan, where it is the next morning already."""
    tomorrow = activity("tokyo.fit", datetime(2026, 11, 26, 20, 0, tzinfo=UTC), utc_offset=TOKYO)
    year = activity_year.of_journal(a_year(tomorrow), 2026, TODAY)
    assert year.last == TODAY
    assert list(year.days)[-1] == date(2026, 11, 27)


# --- the days not known --------------------------------------------------------------------------

JUNE = datetime(2026, 6, 23, 18, 0)
JULY_AFTER = datetime(2026, 7, 13, 7, 0)
JANUARY = datetime(2025, 1, 5, 8, 0)


def with_a_gap(newest: datetime, oldest: datetime, *more: dict, **fields):
    """Two connections: the device's newest at the first, and its oldest at the next, newer."""
    last = datetime(2027, 1, 20, 8, 0)
    return journal_of(
        [activity("january.fit", JANUARY), activity("newest.fit", newest, **fields),
         activity("oldest.fit", oldest), activity("last.fit", last), *more],
        [held(datetime(2026, 6, 23, 20, 0), "a", JANUARY, newest),
         held(datetime(2027, 1, 20, 20, 0), "b", oldest, last)])


def test_the_days_the_device_may_have_deleted_unread():
    year = activity_year.of_journal(with_a_gap(JUNE, JULY_AFTER), 2026, TODAY)
    assert year.unknown == days(date(2026, 6, 24), date(2026, 7, 12))
    assert year.gaps == (activity_year.Gap(date(2026, 6, 24), date(2026, 7, 12)),)
    assert year.since is None


def test_a_day_of_a_gap_with_an_activity_is_known():
    """A backup made meanwhile has it: its day has its shade, the others are not known."""
    journal = with_a_gap(JUNE, JULY_AFTER,
                         activity("backup.fit", datetime(2026, 7, 1, 8, 0), **{"from": "backup"}))
    year = activity_year.of_journal(journal, 2026, TODAY)
    assert year.unknown == days(date(2026, 6, 24), date(2026, 7, 12)) - {date(2026, 7, 1)}
    assert year.gaps == (activity_year.Gap(date(2026, 6, 24), date(2026, 7, 12)),)


@pytest.mark.parametrize("oldest", [datetime(2026, 6, 23, 21, 0), datetime(2026, 6, 24, 6, 0)])
def test_without_a_whole_day_between_there_is_no_gap(oldest):
    year = activity_year.of_journal(with_a_gap(JUNE, oldest), 2026, TODAY)
    assert (year.unknown, year.gaps) == (frozenset(), ())


def test_one_whole_day_between():
    year = activity_year.of_journal(with_a_gap(JUNE, datetime(2026, 6, 25, 6, 0)), 2026, TODAY)
    assert (year.unknown, year.gaps) == (
        {date(2026, 6, 24)}, (activity_year.Gap(date(2026, 6, 24), date(2026, 6, 24)),))


def test_a_gap_whose_every_day_has_an_activity_is_none():
    journal = with_a_gap(JUNE, datetime(2026, 6, 25, 6, 0),
                         activity("backup.fit", datetime(2026, 6, 24, 8, 0),
                                  **{"from": "backup"}))
    year = activity_year.of_journal(journal, 2026, TODAY)
    assert (year.unknown, year.gaps) == (frozenset(), ())


def test_a_gap_over_the_turn_of_the_year():
    """Its days in each year; the gap itself whole in both."""
    journal = with_a_gap(datetime(2026, 12, 20, 8, 0), datetime(2027, 1, 10, 8, 0))
    gap = activity_year.Gap(date(2026, 12, 21), date(2027, 1, 9))
    today = date(2027, 1, 20)
    in_2026 = activity_year.of_journal(journal, 2026, today)
    in_2027 = activity_year.of_journal(journal, 2027, today)
    assert (in_2026.unknown, in_2026.gaps) == (
        days(date(2026, 12, 21), date(2026, 12, 31)), (gap,))
    assert (in_2027.unknown, in_2027.gaps) == (days(date(2027, 1, 1), date(2027, 1, 9)), (gap,))
    in_2025 = activity_year.of_journal(journal, 2025, today)
    assert (in_2025.unknown, in_2025.gaps) == (frozenset(), ())


def test_two_gaps_of_a_year():
    september, october = datetime(2026, 9, 10, 8, 0), datetime(2026, 10, 1, 8, 0)
    journal = with_a_gap(JUNE, JULY_AFTER)
    journal.activities["september"] = activity("september.fit", september)
    journal.activities["october"] = activity("october.fit", october)
    journal.connections = [held(datetime(2026, 6, 23, 20, 0), "a", JANUARY, JUNE),
                           held(datetime(2026, 9, 10, 20, 0), "b", JULY_AFTER, september),
                           connection(datetime(2026, 9, 11, 8, 0), "c"),  # none held
                           held(AT, "now", october, NOVEMBER)]
    year = activity_year.of_journal(journal, 2026, TODAY)
    assert year.gaps == (activity_year.Gap(date(2026, 6, 24), date(2026, 7, 12)),
                         activity_year.Gap(date(2026, 9, 11), date(2026, 9, 30)))
    assert year.unknown == (days(date(2026, 6, 24), date(2026, 7, 12))
                            | days(date(2026, 9, 11), date(2026, 9, 30)))


@pytest.mark.parametrize(("newest", "zone", "first"), [
    (datetime(2026, 6, 23, 18, 0, tzinfo=UTC), TOKYO, date(2026, 6, 25)),  # of 24 June there
    (datetime(2026, 6, 23, 5, 0, tzinfo=UTC), HONOLULU, date(2026, 6, 23)),  # of 22 June there
])
def test_a_gap_lies_between_the_days_of_the_place(newest, zone, first):
    """The newest before it is of 23 June on this computer's calendar."""
    year = activity_year.of_journal(with_a_gap(newest, JULY_AFTER, utc_offset=zone), 2026, TODAY)
    assert year.gaps == (activity_year.Gap(first, date(2026, 7, 12)),)
    assert year.unknown == days(first, date(2026, 7, 12))


def test_a_gap_whose_activity_s_line_is_lost_is_on_this_computer_s_calendar():
    journal = with_a_gap(JUNE, JULY_AFTER)
    del journal.activities["key of newest.fit"]
    year = activity_year.of_journal(journal, 2026, TODAY)
    assert (min(year.unknown), max(year.unknown)) == (date(2026, 6, 24), date(2026, 7, 12))


def test_a_day_after_today_is_never_unknown():
    journal = with_a_gap(JUNE, datetime(2026, 12, 20, 8, 0))
    year = activity_year.of_journal(journal, 2026, date(2026, 12, 1))
    assert year.last == date(2026, 12, 1)
    assert date(2026, 12, 20) in year.days  # ahead of this computer's clock
    assert max(year.unknown) == date(2026, 12, 1)
