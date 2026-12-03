"""The numbers of an activity's elevation profile, without a screen: its records along the
distance from the start (along the time since its first record when they give no distance that
grows), the elevation of each in the units of its device, a gap where a record gives no
elevation or no distance and where the records stop for a while (a pause, the chart's GAP_S);
records before the first that gives a distance (the device still finding its position) are left
out. For the drawing the line is brought down to at most two points a pixel column, the lowest
and the highest in their order (the chart's brought_down), so that no peak is lost. The cursor is
always on a record: the one nearest to a place, or to the chart's time (none in a pause); the
keys move it by a hundredth or a tenth of the profile, or to its first or last record. A lap is
a stretch of the profile, from its first record to its last, drawn at least MIN_BAND pixels
wide. The axes have round values: the elevation as on the chart, the distance in kilometres or
miles (the device's); the words of the axis and of the cursor are in gui/words.py, from the
records themselves, never from the line brought down.
Has: no attribute of the window; a Profile keeps all it needs."""
from __future__ import annotations

import bisect
from dataclasses import dataclass

from openexpress import since_last
from openexpress.gui.activity_chart import (
    Axis,
    Series,
    brought_down,
    line_pieces,
    round_step,
    time_axis,
    value_axis,
)
from openexpress.gui.activity_chart import nearest as nearest_in_time
from openexpress.gui.words import (
    METRES_A_FOOT,
    METRES_A_MILE,
    activity_clock,
    profile_cursor_text,
    profile_place_text,
    profile_tick,
)

KEY_STEP = 100  # an arrow moves the cursor by a hundredth of the profile…
PAGE_STEP = 10  # …Page Up and Page Down by a tenth
MIN_BAND = 2  # pixels: a lap is drawn at least this wide


@dataclass(frozen=True)
class Profile:
    """The elevation profile of an activity. `by`: "distance" (`along` in metres from the
    start) or "time" (`along` in seconds since its first record); `values`: the elevation of
    each record in the units of its device (`units`: feet when it shows feet, else metres),
    None where it gives none; `times`: each record's time since the first record of the
    activity, the chart's time and the cursor's; `pieces`: the ranges [first, last) of the
    line. `along` never goes back."""

    by: str
    along: tuple[float, ...]
    values: tuple[float | None, ...]
    times: tuple[float, ...]
    pieces: tuple[tuple[int, int], ...]
    units: since_last.Units

    @property
    def length(self) -> float:
        """The end of its axis, which begins at 0: the distance or the time of its last
        record."""
        return self.along[-1]


def _grows(samples) -> bool:
    distances = [s.distance for s in samples if s.distance is not None]
    return len(distances) >= 2 and max(distances) > distances[0]


def profile_of(data) -> Profile | None:
    """The profile of an activity (fit.ActivityData) from its records; None with fewer than
    two elevations."""
    from openexpress.one_activity import units_of_file

    samples = data.samples
    if not samples:
        return None
    units = units_of_file(data)
    origin = samples[0].time
    per = METRES_A_FOOT if units.feet else 1.0

    def height(sample) -> float | None:
        return None if sample.altitude is None else sample.altitude / per

    if _grows(samples):
        first = next(i for i, s in enumerate(samples) if s.distance is not None)
        kept = samples[first:]
        along, values, reach = [], [], 0.0
        for s in kept:
            if s.distance is not None:
                reach = s.distance if not along else max(reach, s.distance)
            along.append(reach)
            # A record without a distance has no place of its own: a gap in the line.
            values.append(height(s) if s.distance is not None else None)
        by = "distance"
    else:
        kept = samples
        along = [float(s.time - origin) for s in kept]
        values = [height(s) for s in kept]
        by = "time"
    if sum(v is not None for v in values) < 2:
        return None
    times = tuple(float(s.time - origin) for s in kept)
    return Profile(by, tuple(float(a) for a in along), tuple(values), times,
                   tuple(line_pieces(times, values)), units)


def drawn(profile: Profile, columns: int) -> list[list[tuple[float, float]]]:
    """The pieces of the line, each brought down to at most two points for each of `columns`
    columns of the axis from 0 to its length: the lowest and the highest of a column, in their
    order."""
    return [brought_down(list(zip(profile.along[first:last], profile.values[first:last],
                                  strict=True)), 0, profile.length, columns)
            for first, last in profile.pieces]


def nearest(profile: Profile, place: float) -> int:
    """The record nearest to `place` on the axis (metres or seconds); of records at one place
    (a stop), the first."""
    along = profile.along
    i = bisect.bisect_left(along, place)
    return min((j for j in (i - 1, i) if 0 <= j < len(along)),
               key=lambda j: (abs(along[j] - place), j))


def at_time(profile: Profile, seconds: float) -> int | None:
    """The record at the chart's time `seconds` (its cursor placed there): the nearest in time,
    None in a pause or before the first record of the profile (none within half of GAP_S)."""
    return nearest_in_time(profile.times, seconds)


def cursor_after(profile: Profile, cursor: int | None, key: str) -> int:
    """The cursor (a record) after a key: "right" and "left" to the next record at least a
    hundredth of the profile away (never stuck at a stop), "page up" and "page down" a tenth
    forward and back (as on a slider), "home" and "end" to the first and the last; without a
    cursor yet, forward starts at the first record and back at the last."""
    along, last = profile.along, len(profile.along) - 1
    forward = key in ("right", "page up")
    if key == "home" or (cursor is None and forward):
        return 0
    if key == "end" or cursor is None:
        return last
    step = (along[-1] - along[0]) / (PAGE_STEP if key in ("page up", "page down") else KEY_STEP)
    if forward:
        return min(bisect.bisect_left(along, along[cursor] + step), last)
    return max(bisect.bisect_right(along, along[cursor] - step) - 1, 0)


def lap_stretch(profile: Profile, start: float, end: float) -> tuple[float, float] | None:
    """A lap (its start and end on the chart's time) as a stretch of the axis: from its first
    record to its last; None when the profile has no record in it."""
    first = bisect.bisect_left(profile.times, start)
    last = bisect.bisect_right(profile.times, end) - 1
    if first > last:
        return None
    return profile.along[first], profile.along[last]


def band(stretch: tuple[float, float], length: float, width: float) -> tuple[float, float]:
    """A stretch of an axis from 0 to `length` on a plot `width` pixels wide, as its left and
    right edge in pixels: at least MIN_BAND apart (a shorter one widened about its middle),
    within the plot."""
    left, right = (width * place / length if length > 0 else 0.0 for place in stretch)
    if right - left >= MIN_BAND:
        return left, right
    middle = min(max((left + right) / 2, MIN_BAND / 2), width - MIN_BAND / 2)
    return middle - MIN_BAND / 2, middle + MIN_BAND / 2


def _per_unit(profile: Profile) -> float:
    return METRES_A_MILE if profile.units.miles else 1000.0


def distance_axis(profile: Profile, count: int) -> Axis:
    """The axis under the profile, about `count` round steps from 0 to its end: kilometres or
    miles (the device's); along the time, the chart's axis of the time."""
    if profile.by == "time":
        return time_axis(profile.length, count)
    span = profile.length / _per_unit(profile)
    return Axis(0, span, round_step(span, count))


def elevation_axis(profile: Profile, count: int) -> Axis:
    """The axis of the elevation, as on the chart: round whole values around all of them, at
    least 10 metres or feet."""
    return value_axis(Series("elevation", profile.along, profile.values, profile.units), count)


def tick_text(profile: Profile, value: float, step: float) -> str:
    """A value of the axis under the profile: a distance with its unit ("2.5 km"), or a time
    since the start ("1:20:00")."""
    if profile.by == "time":
        return activity_clock(value)
    return profile_tick(value, step, profile.units.miles)


def cursor_text(profile: Profile, cursor: int | None) -> str:
    """The words of the cursor: the distance from the start (or the time) and the elevation of
    its record ("12.40 km · 431 m"); "no reading" without a record (a pause) or without an
    elevation there."""
    if cursor is None:
        return profile_cursor_text(None, None, profile.units)
    place = profile.along[cursor]
    where = (activity_clock(place) if profile.by == "time"
             else profile_place_text(place, profile.units.miles))
    return profile_cursor_text(where, profile.values[cursor], profile.units)
