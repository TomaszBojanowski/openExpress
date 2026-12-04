"""The numbers of an activity's elevation profile (gui/activity_profile.py), without a screen:
the records along the distance in the units of the device, the start without a distance left
out, a gap at a pause, at a record without an elevation and at one without a distance, the
profile along the time when the records give no distance; the line brought down to two points
a column with every column's lowest and highest kept (a day-long run recorded every second);
the record nearest to a place and to the chart's time, the keys, a lap as a stretch at least two
pixels wide, the axes and the words of the axis and of the cursor in English and in Polish.
Every value is made up, as a watch would record it."""

import math
import random
from itertools import pairwise

import pytest

from openexpress import fit, i18n

START = 1_700_000_000  # a Unix time
RUNNING, TRAINING = 1, 10
NB = "\u00a0"
DOT = "\u00a0· "  # caption(): the parts of a line, a hard space before the dot


def profiles():
    from openexpress.gui import activity_profile
    return activity_profile


@pytest.fixture(params=["en", "pl"])
def language(request):
    i18n.setup(request.param)
    yield request.param
    i18n.setup("en")


def sample(second, **values):
    return fit.Sample(START + second, **values)


def activity(samples, sport=RUNNING, units=None):
    distance = max((s.distance or 0 for s in samples), default=0)
    return fit.ActivityData(fit.FileState.WHOLE, start=START, sport=sport, distance=distance,
                            samples=tuple(samples), units=units)


def terrain(metres: float) -> float:
    """The height of a made-up hilly loop at `metres` from the start: a long climb and
    descent, shorter hills on it, small bumps."""
    return (212 + 58 * math.sin(metres / 1300) + 23 * math.sin(metres / 410 + 1.1)
            + 6 * math.sin(metres / 97 + 2.3))


FINDING = 8  # seconds the watch looks for its position: records without a distance
STOP = range(1500, 1540)  # standing at a crossing: the distance stays, the records go on
PAUSE = (3000, 3180)  # the watch paused: no records in between
NO_HEIGHT = range(3600, 3620)  # the barometer's value not given
END = 4800


def hilly_run(seed=7):
    """A run of 1:20:00 with 180 s paused, recorded every second: about 2.9 m/s, slower up the
    hills, a barometer's elevation with a little noise."""
    rng = random.Random(seed)
    samples, distance = [], 0.0
    for second in range(END):
        if PAUSE[0] <= second < PAUSE[1]:
            continue
        moving = second >= FINDING and second not in STOP and second != PAUSE[1]
        if moving:
            slope = (terrain(distance + 5) - terrain(distance)) / 5
            distance += max(1.6, 2.9 - 12 * slope + rng.gauss(0, 0.15))
        height = None if second in NO_HEIGHT else round(terrain(distance)
                                                        + rng.gauss(0, 0.1), 1)
        samples.append(sample(second, altitude=height, heart_rate=150,
                              distance=None if second < FINDING else round(distance, 2)))
    return activity(samples)


def ultra(seconds=86_400, seed=3):
    """A mountain run of 24 h recorded every second: 86 400 records, about 1.6 m/s, long climbs
    of several hundred metres."""
    rng = random.Random(seed)
    samples, distance = [], 0.0
    for second in range(seconds):
        distance += 1.6 + rng.gauss(0, 0.2)
        height = (1200 + 650 * math.sin(distance / 9000) + 180 * math.sin(distance / 2100 + 0.7)
                  + 40 * math.sin(distance / 430 + 1.9) + rng.gauss(0, 0.3))
        samples.append(sample(second, distance=round(distance, 2), altitude=round(height, 1)))
    return activity(samples)


def at(profile, second: int) -> int:
    """The index of the record of the run made `second` seconds after its first."""
    return profile.times.index(float(second))


# --- the series ------------------------------------------------------------------------------


def test_the_profile_of_a_run_goes_along_its_distance_from_the_first_record_that_has_one():
    data = hilly_run()
    profile = profiles().profile_of(data)
    with_distance = [s for s in data.samples if s.distance is not None]
    assert profile.by == "distance"
    assert len(profile.along) == len(data.samples) - FINDING
    assert profile.along[0] == with_distance[0].distance
    assert profile.times[0] == FINDING
    assert profile.length == with_distance[-1].distance
    assert profile.values[0] == with_distance[0].altitude  # metres on a device in metres
    assert all(b >= a for a, b in pairwise(profile.along))


def test_a_pause_and_a_stretch_without_an_elevation_are_gaps_a_stop_is_not():
    profile = profiles().profile_of(hilly_run())
    ends = [profile.times[last - 1] for _first, last in profile.pieces]
    starts = [profile.times[first] for first, _last in profile.pieces]
    assert starts == [FINDING, PAUSE[1], NO_HEIGHT[-1] + 1]
    assert ends == [PAUSE[0] - 1, NO_HEIGHT[0] - 1, END - 1]
    stop = [profile.along[at(profile, s)] for s in STOP]
    assert len(set(stop)) == 1  # at the crossing the distance stays, the line goes on
    assert profile.values[at(profile, NO_HEIGHT[0])] is None


def test_a_record_without_a_distance_on_the_way_is_a_gap_where_the_distance_stays():
    data = activity([sample(s, distance=None if s == 3 else s * 3.0, altitude=300.0 + s)
                     for s in range(6)])
    profile = profiles().profile_of(data)
    assert profile.along == (0.0, 3.0, 6.0, 6.0, 12.0, 15.0)
    assert profile.values == (300.0, 301.0, 302.0, None, 304.0, 305.0)
    assert profile.pieces == ((0, 3), (4, 6))


def test_a_device_in_feet_gives_feet_the_distance_stays_in_metres():
    data = activity([sample(s, distance=s * 3.0, altitude=304.8 + s) for s in range(3)],
                    units=fit.Units("statute", "statute", "statute"))
    profile = profiles().profile_of(data)
    assert profile.units.feet and profile.units.miles
    assert profile.along == (0.0, 3.0, 6.0)
    assert [round(v, 3) for v in profile.values] == [1000.0, round(305.8 / 0.3048, 3),
                                                     round(306.8 / 0.3048, 3)]


@pytest.mark.parametrize("distance", [None, 0.0])
def test_without_a_distance_that_grows_the_profile_goes_along_the_time(distance):
    """A session in a gym on a watch with a barometer: an elevation, no distance (or 0 m)."""
    data = activity([sample(s * 2, distance=distance, altitude=214.0 + (s % 3) * 0.2)
                     for s in range(30)], sport=TRAINING)
    profile = profiles().profile_of(data)
    assert profile.by == "time"
    assert profile.along == profile.times == tuple(float(s * 2) for s in range(30))
    assert profiles().distance_axis(profile, 4).step == 15  # the chart's axis of the time


def test_no_profile_without_two_elevations():
    profile_of = profiles().profile_of
    assert profile_of(activity([])) is None
    assert profile_of(activity([sample(s, distance=s * 3.0) for s in range(10)])) is None
    assert profile_of(activity([sample(s, distance=s * 3.0, altitude=300.0 if s == 4 else None)
                                for s in range(10)])) is None


# --- the drawing -----------------------------------------------------------------------------


def test_a_day_long_run_is_brought_down_to_two_points_a_column_keeping_every_peak():
    data = ultra()
    assert len(data.samples) == 86_400
    profile = profiles().profile_of(data)
    columns = 1000
    (line,) = profiles().drawn(profile, columns)
    scale = columns / profile.length
    per_column = {}
    for x, _v in line:
        per_column[int(x * scale)] = per_column.get(int(x * scale), 0) + 1
    # At most two a column; the last record lies on the right edge, a column of its own.
    assert max(per_column.values()) <= 2 and len(line) <= 2 * columns + 1
    assert all(b[0] >= a[0] for a, b in pairwise(line))
    kept = set(line)
    lowest, highest = {}, {}
    for point in zip(profile.along, profile.values, strict=True):
        column = int(point[0] * scale)
        if column not in lowest or point[1] < lowest[column][1]:
            lowest[column] = point
        if column not in highest or point[1] > highest[column][1]:
            highest[column] = point
    assert all(lowest[c] in kept and highest[c] in kept for c in lowest)
    assert min(v for _x, v in line) == min(profile.values)
    assert max(v for _x, v in line) == max(profile.values)


def test_a_short_line_is_drawn_whole_in_its_pieces():
    profile = profiles().profile_of(hilly_run())
    pieces = profiles().drawn(profile, 5000)
    assert [len(p) for p in pieces] == [last - first for first, last in profile.pieces]


# --- the cursor ------------------------------------------------------------------------------


def test_the_record_nearest_to_a_place():
    profile = profiles().profile_of(hilly_run())
    nearest, along = profiles().nearest, profile.along
    middle = len(along) // 2
    assert nearest(profile, along[middle]) == middle
    assert nearest(profile, (along[middle] + along[middle + 1]) / 2 - 0.01) == middle
    assert nearest(profile, -100) == 0
    assert nearest(profile, along[-1] + 100) == len(along) - 1
    # At the crossing the distance stays: a place there is the record of the arrival, the
    # first at that distance.
    assert nearest(profile, along[at(profile, STOP[5])]) == at(profile, STOP[0] - 1)


def test_the_record_at_the_chart_s_time_and_none_in_the_pause():
    profile = profiles().profile_of(hilly_run())
    assert profiles().at_time(profile, 1000) == at(profile, 1000)
    assert profiles().at_time(profile, 1000.4) == at(profile, 1000)
    assert profiles().at_time(profile, (PAUSE[0] + PAUSE[1]) / 2) is None
    assert profiles().at_time(profile, 0) == 0  # still finding its position: the first record


def test_the_keys_move_the_cursor_a_hundredth_or_a_tenth_and_never_stick_at_a_stop():
    profile = profiles().profile_of(hilly_run())
    after, along, last = profiles().cursor_after, profile.along, len(profile.along) - 1
    hundredth = (along[-1] - along[0]) / 100
    assert after(profile, None, "right") == after(profile, None, "page up") == 0
    assert after(profile, None, "left") == after(profile, None, "page down") == last
    assert after(profile, 500, "home") == 0 and after(profile, 500, "end") == last
    for start, key, share in ((1000, "right", 100), (1000, "page up", 10),
                              (3000, "left", 100), (3000, "page down", 10)):
        moved = after(profile, start, key)
        step = (along[-1] - along[0]) / share
        assert abs(along[moved] - along[start]) >= step
        nearer = moved - 1 if key in ("right", "page up") else moved + 1
        assert abs(along[nearer] - along[start]) < step  # the next such record, no further
    stop = at(profile, STOP[0])
    beyond = after(profile, stop, "right")
    assert profile.times[beyond] > STOP[-1] and along[beyond] - along[stop] >= hundredth
    assert after(profile, 0, "left") == 0 and after(profile, last, "right") == last


# --- a lap -----------------------------------------------------------------------------------


def test_a_lap_is_the_stretch_from_its_first_record_to_its_last():
    profile = profiles().profile_of(hilly_run())
    stretch = profiles().lap_stretch(profile, 1200.0, 2400.0)
    assert stretch == (profile.along[at(profile, 1200)], profile.along[at(profile, 2400)])
    assert profiles().lap_stretch(profile, PAUSE[0] + 10.0, PAUSE[1] - 10.0) is None


@pytest.mark.parametrize(("stretch", "edges"), [
    ((2000.0, 4000.0), (60.0, 120.0)),  # a lap of 2 km of 10 km, 300 px
    ((5000.0, 5003.0), (149.045, 151.045)),  # a rest in place: 2 px about its middle
    ((0.0, 1.0), (0.0, 2.0)),  # at the start, within the plot
    ((9999.0, 10_000.0), (298.0, 300.0)),  # at the end, within the plot
])
def test_a_lap_is_drawn_at_least_two_pixels_wide(stretch, edges):
    left, right = profiles().band(stretch, 10_000.0, 300.0)
    assert (round(left, 3), round(right, 3)) == edges
    assert right - left >= profiles().MIN_BAND


# --- the axes and the words ------------------------------------------------------------------


def walk(metres=3300.0, units=None, height=431.0):
    """A walk of `metres` every 3 m, a second apart, the elevation `height` and on."""
    count = round(metres / 3) + 1
    return activity([sample(s, distance=s * 3.0, altitude=height + s * 0.01)
                     for s in range(count)], units=units)


@pytest.mark.parametrize(("units", "count", "step", "ticks"), [
    (None, 4, 1.0, (0, 1, 2, 3)),
    (fit.Units("statute", "statute", "statute"), 8, 0.5, (0, 0.5, 1.0, 1.5, 2.0)),
])
def test_the_distance_axis_is_in_the_device_s_units(units, count, step, ticks):
    axis = profiles().distance_axis(profiles().profile_of(walk(units=units)), count)
    assert (axis.low, axis.step, axis.ticks) == (0, step, ticks)


def test_the_elevation_axis_is_the_chart_s_whole_steps_around_every_value():
    profile = profiles().profile_of(ultra(seconds=20_000))
    axis = profiles().elevation_axis(profile, 4)
    values = [v for v in profile.values if v is not None]
    assert axis.step == int(axis.step) and axis.low <= min(values) and axis.high >= max(values)


def test_the_words_of_the_distance_axis(language):
    profile = profiles().profile_of(walk())
    miles = profiles().profile_of(walk(units=fit.Units("statute", "statute", "statute")))
    text = profiles().tick_text
    comma = {"en": ".", "pl": ","}[language]
    assert [text(profile, v, 1.0) for v in (0, 1, 3)] == ["0 km", "1 km", "3 km"]
    assert text(profile, 2.5, 0.5) == f"2{comma}5 km"
    assert text(miles, 0.5, 0.5) == f"0{comma}5 mi"
    gym = profiles().profile_of(activity([sample(s, altitude=214.0) for s in range(0, 9000, 60)],
                                         sport=TRAINING))
    assert text(gym, 4800, 1200) == "1:20:00"


def test_the_words_of_the_cursor(language):
    data = activity([sample(0, distance=0.0, altitude=430.0),
                     sample(1, distance=12_400.0, altitude=431.2),
                     sample(2, distance=12_410.0, altitude=None)])
    profile = profiles().profile_of(data)
    words = profiles().cursor_text
    comma = {"en": ".", "pl": ","}[language]
    nothing = {"en": "no reading", "pl": "brak odczytu"}[language]
    assert words(profile, 0) == f"0{comma}00{NB}km{DOT}430{NB}m"
    assert words(profile, 1) == f"12{comma}40{NB}km{DOT}431{NB}m"
    assert words(profile, 2) == f"12{comma}41{NB}km{DOT}{nothing}"
    assert words(profile, None) == nothing
    feet = profiles().profile_of(activity(data.samples[:2],
                                          units=fit.Units("statute", "statute", "statute")))
    assert words(feet, 1) == f"7{comma}71{NB}mi{DOT}1415{NB}ft"
    gym = profiles().profile_of(activity([sample(s, altitude=431.0) for s in range(0, 9000, 60)],
                                         sport=TRAINING))
    assert words(gym, profiles().nearest(gym, 3970)) == f"1:06:00{DOT}431{NB}m"


def test_a_place_on_the_axis_under_the_profile():
    """Kilometres or miles from the start, or the seconds of a profile along the time."""
    profile = profiles().profile_of(walk())
    assert profiles().place_of(profile, 1500.0) == 1.5
    statute = fit.Units("statute", "statute", "statute")
    profile = profiles().profile_of(walk(units=statute))
    assert profiles().place_of(profile, 1609.344) == pytest.approx(1.0)
    timed = profiles().profile_of(activity([sample(s, altitude=100.0 + s) for s in range(60)],
                                           sport=10))
    assert timed.by == "time" and profiles().place_of(timed, 30.0) == 30.0


def test_the_name_of_the_profile_for_a_screen_reader(language):
    from openexpress.gui import words

    said = {"en": ("Elevation along the distance", "Elevation over time"),
            "pl": ("Wysokość wzdłuż dystansu", f"Wysokość w{NB}czasie")}[language]
    assert (words.profile_accessible_name("distance"), words.profile_accessible_name("time")) \
        == said
