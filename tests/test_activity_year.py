"""The year of a device from its activity journal (activity_year.py): its days, each on the
calendar of the place its activities were recorded at, the shade of a day by how long its
activities took, the totals. Made-up journals only."""

import time
from datetime import UTC, date, datetime

import pytest
from fakes import journal_activity as activity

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
