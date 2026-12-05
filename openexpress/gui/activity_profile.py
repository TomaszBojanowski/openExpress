"""An activity's elevation profile: its records along the distance from the start (along the time
since its first record when they give no distance that grows), the elevation of each in the units
of its device, a gap where a record gives no elevation or no distance and where the records stop
for a while (a pause, the chart's GAP_S); records before the first that gives a distance (the
device still finding its position) are left out. For the drawing the line is brought down to at
most two points a pixel column, the lowest and the highest in their order (the chart's
brought_down), so that no peak is lost. The cursor is always on a record: the one nearest to a
place, or to the chart's time (none in a pause); the keys move it by a hundredth or a tenth of
the profile, or to its first or last record. A lap chosen is a stretch of the profile, from its
first record to its last, a band behind the line with stronger edges (the chart's shade), drawn at
least MIN_BAND pixels wide: a lap standing still is its two edges. The axes have round values: the
elevation as on the chart, the distance in kilometres or miles (the device's); the words of the
axis and of the cursor are in gui/words.py, from the records themselves, never from the line
brought down. The numbers need no screen; the widget (ElevationProfile) draws the line in the
accent colour over a fainter fill, its axes and its cursor with Cairo (with high contrast as the
chart: a thicker line, its words in the full colour of the text, a lap's edges stronger), and is
moved as a slider: a click, a drag, the arrows, Page Up and Page Down, Home and End. A finger
moved up or down on it is the page's (its scrolled window pans it).
Has: no attribute of the window; a Profile keeps all it needs, the widget its cursor."""
from __future__ import annotations

import bisect
import math
from dataclasses import dataclass
from itertools import pairwise
from typing import ClassVar

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")

from gi.repository import Gdk, GObject, Gtk  # noqa: E402 - imports must follow gi.require_version

from openexpress import since_last  # noqa: E402
from openexpress.gui import activity_chart  # noqa: E402 - its drawing helpers, as it has them
from openexpress.gui.activity_chart import (  # noqa: E402
    LAP_SHADE,
    Axis,
    Plot,
    Series,
    brought_down,
    line_pieces,
    line_width,
    round_step,
    time_axis,
    value_axis,
)
from openexpress.gui.activity_chart import nearest as nearest_in_time  # noqa: E402
from openexpress.gui.activity_colours import accent_colour, high_contrast  # noqa: E402
from openexpress.gui.focus import FRAME_SHADE, THE_WINDOW_S, take_focus  # noqa: E402
from openexpress.gui.words import (  # noqa: E402
    METRES_A_FOOT,
    METRES_A_MILE,
    activity_clock,
    chart_tick,
    chart_unit,
    profile_accessible_name,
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


def widest_readings(profile: Profile) -> tuple[str, ...]:
    """The words of the cursor at their widest: at the last record (the longest distance or
    time) with the highest and the lowest elevation and with none, and without a record."""
    last = len(profile.along) - 1
    where = (activity_clock(profile.along[last]) if profile.by == "time"
             else profile_place_text(profile.along[last], profile.units.miles))
    values = [v for v in profile.values if v is not None]
    return (profile_cursor_text(where, max(values), profile.units),
            profile_cursor_text(where, min(values), profile.units),
            profile_cursor_text(where, None, profile.units),
            profile_cursor_text(None, None, profile.units))


# --- the drawing -----------------------------------------------------------------------------

PROFILE_HEIGHT = 150  # pixels of the profile's widget
PROFILE_FILL = 0.18  # the strength of the accent colour under its line
EDGE_SHADE = 0.6  # the strength of the accent colour of a lap's edges, a pixel wide…
HIGH_CONTRAST_EDGE = 2  # …with high contrast two pixels wide, in the full accent colour
TICK_GAP = 24  # pixels at least between two values of the axis under the profile


def place_of(profile: Profile, along: float) -> float:
    """A place on the profile (metres from the start, or seconds) on the axis under it:
    kilometres or miles, or the seconds themselves."""
    return along if profile.by == "time" else along / _per_unit(profile)


def _width(area, text: str) -> int:
    return activity_chart.axis_layout(area, text).get_pixel_size()[0]


def plot_of(area, width: int, height: int) -> Plot:
    """The place of the plot in a widget of this size: room for the unit on top, the elevations
    on the left and the axis under it (its last value's half beyond the plot); as many round
    values as fit, those under the plot at least TICK_GAP apart."""
    profile = area.profile
    text_height = activity_chart.axis_layout(area, "0").get_pixel_size()[1]
    top, bottom = text_height + 8, height - text_height - 6
    heights = elevation_axis(profile, max(2, int((bottom - top) // 40)))
    left = max(_width(area, chart_tick("elevation", v, heights.step)) for v in heights.ticks) + 8
    span = place_of(profile, profile.length)
    plot = None
    for count in range(max(2, int((width - left) // 40)), 1, -1):
        axis = distance_axis(profile, count)
        texts = [(v, _width(area, tick_text(profile, v, axis.step))) for v in axis.ticks]
        right = width - max(8, texts[-1][1] / 2 + 2) if texts else width - 8
        plot = Plot(left, top, right, bottom, Axis(0, span, axis.step), heights, False)
        if all(plot.x(b) - plot.x(a) >= (wa + wb) / 2 + TICK_GAP
               for (a, wa), (b, wb) in pairwise(texts)):
            break
    return plot


def _drawn_pieces(area, plot: Plot) -> list:
    """The pieces of the line brought down to the plot's width, kept until the width changes."""
    key = (plot.left, plot.right)
    if area.drawn is None or area.drawn[0] != key:
        area.drawn = (key, drawn(area.profile, max(1, int(plot.right - plot.left))))
    return area.drawn[1]


def lap_columns(area, plot: Plot) -> tuple[int, int] | None:
    """The columns of pixels from the first to past the last of the band of the lap chosen;
    None without one."""
    if area.lap is None:
        return None
    left, right = band(area.lap, area.profile.length, plot.right - plot.left)
    first = round(plot.left + left)
    return first, max(round(plot.left + right), first + MIN_BAND)


def _draw_lap(cr, plot: Plot, columns: tuple[int, int], accent) -> None:
    """The band of the lap chosen down the plot, its edges a pixel wide and stronger (with high
    contrast two pixels and in the full accent colour, a band of two pixels all edge)."""
    first, past = columns
    top, tall = plot.top, plot.bottom - plot.top
    cr.set_source_rgba(accent.red, accent.green, accent.blue, LAP_SHADE)
    cr.rectangle(first, top, past - first, tall)
    cr.fill()
    strong = high_contrast()
    edge = min(HIGH_CONTRAST_EDGE if strong else 1, (past - first) / 2)
    cr.set_source_rgba(accent.red, accent.green, accent.blue, 1.0 if strong else EDGE_SHADE)
    cr.rectangle(first, top, edge, tall)
    cr.rectangle(past - edge, top, edge, tall)
    cr.fill()


def _draw(area, cr, width: int, height: int) -> None:
    """The draw function of the profile (Gtk.DrawingArea): the band of a lap chosen, grid,
    elevations, the unit, the axis under it, the line over its fill, the cursor and, with the
    keyboard's focus, a frame."""
    profile = area.profile
    plot = plot_of(area, width, height)
    fg, accent = area.get_color(), accent_colour()
    text_height = activity_chart.axis_layout(area, "0").get_pixel_size()[1]
    text = activity_chart.axis_text  # read each time: the chart's own, also when replaced
    columns = lap_columns(area, plot)
    if columns is not None:  # the lap chosen under the page: behind the line
        _draw_lap(cr, plot, columns, accent)
    activity_chart.grid_lines(cr, plot, fg, plot.values.ticks)
    for value in plot.values.ticks:
        text(area, cr, chart_tick("elevation", value, plot.values.step), plot.left - 6,
             round(plot.y(value)) + 0.5 - text_height / 2, 1, fg)
    text(area, cr, chart_unit("elevation", profile.units), 0, 0, 0, fg)
    for value in plot.times.ticks:
        text(area, cr, tick_text(profile, value, plot.times.step), plot.x(value),
             plot.bottom + 4, 0.5, fg)
    cr.save()
    cr.rectangle(plot.left, plot.top - 2, plot.right - plot.left, plot.bottom - plot.top + 4)
    cr.clip()
    pieces = [[(plot.x(place_of(profile, along)), plot.y(value)) for along, value in piece]
              for piece in _drawn_pieces(area, plot)]
    cr.set_source_rgba(accent.red, accent.green, accent.blue, PROFILE_FILL)
    for piece in pieces:
        if len(piece) > 1:
            cr.move_to(piece[0][0], plot.bottom)
            for point in piece:
                cr.line_to(*point)
            cr.line_to(piece[-1][0], plot.bottom)
            cr.close_path()
            cr.fill()
    cr.set_source_rgba(accent.red, accent.green, accent.blue, 1)
    cr.set_line_width(line_width())
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    for piece in pieces:
        if len(piece) == 1:
            cr.arc(*piece[0], 1.5, 0, 2 * math.pi)
            cr.fill()
            continue
        cr.move_to(*piece[0])
        for point in piece[1:]:
            cr.line_to(*point)
        cr.stroke()
    cr.restore()
    if area.cursor is not None:
        x = round(plot.x(place_of(profile, profile.along[area.cursor]))) + 0.5
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.5)
        cr.set_line_width(1)
        cr.move_to(x, plot.top)
        cr.line_to(x, plot.bottom)
        cr.stroke()
        value = profile.values[area.cursor]
        if value is not None:  # on a gap the line alone
            cr.arc(x, plot.y(value), 4.5, 0, 2 * math.pi)
            cr.set_source_rgba(accent.red, accent.green, accent.blue, 1)
            cr.fill_preserve()
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 1)  # seen on the line too
            cr.set_line_width(1.5)
            cr.stroke()
    if area.has_visible_focus():
        cr.set_source_rgba(accent.red, accent.green, accent.blue, FRAME_SHADE)
        cr.set_line_width(2)
        cr.rectangle(1, 1, width - 2, height - 2)
        cr.stroke()


# --- the widget ------------------------------------------------------------------------------


def _drag_begin(gesture, x, _y) -> None:
    area = gesture.get_widget()
    take_focus(area)
    area.drag_from = x
    _place_at(area, x)


def _drag_update(gesture, dx, _dy) -> None:
    area = gesture.get_widget()
    _place_at(area, area.drag_from + dx)


def _place_at(area, x: float) -> None:
    """The cursor at the record nearest to the place under `x` (pixels in the widget)."""
    profile = area.profile
    plot = plot_of(area, area.get_width(), area.get_height())
    place = min(max(plot.time(x), 0.0), plot.times.high)
    area.place(nearest(profile, place if profile.by == "time" else place * _per_unit(profile)))


KEYS = {Gdk.KEY_Left: "left", Gdk.KEY_KP_Left: "left", Gdk.KEY_Right: "right",
        Gdk.KEY_KP_Right: "right", Gdk.KEY_Page_Up: "page up", Gdk.KEY_KP_Page_Up: "page up",
        Gdk.KEY_Page_Down: "page down", Gdk.KEY_KP_Page_Down: "page down",
        Gdk.KEY_Home: "home", Gdk.KEY_KP_Home: "home", Gdk.KEY_End: "end", Gdk.KEY_KP_End: "end"}


def _key_pressed(controller, keyval, _keycode, state) -> bool:
    key = KEYS.get(keyval)
    if key is None or state & THE_WINDOW_S:
        return False
    area = controller.get_widget()
    area.place(cursor_after(area.profile, area.cursor, key))
    return True


def _redraw(controller) -> None:
    controller.get_widget().queue_draw()


class ElevationProfile(Gtk.DrawingArea):
    """The elevation profile and its cursor; a click, a drag and the keys move the cursor,
    told to the page (cursor-moved, at the chart's time of its record) with its words
    (reading). A screen reader has it as a slider: its value the distance of the cursor (or its
    time), the words of that value the reading, `idle` (the lowest and the highest point) until
    the cursor is placed. The lap chosen on the page is a band (`lap`: its stretch of the axis).
    Its handlers reach it through their controller."""

    __gtype_name__ = "OpenExpressElevationProfile"
    # The cursor moved here, at this time since the first record of the activity.
    # The reading of the cursor, wherever it was placed from.
    __gsignals__: ClassVar[dict] = {
        "cursor-moved": (GObject.SignalFlags.RUN_FIRST, None, (float,)),
        "reading": (GObject.SignalFlags.RUN_FIRST, None, (str,))}

    def __init__(self, profile: Profile, idle: str = ""):
        super().__init__(content_height=PROFILE_HEIGHT, hexpand=True, focusable=True,
                         accessible_role=Gtk.AccessibleRole.SLIDER)
        self.profile = profile
        self.cursor: int | None = None  # the record of the cursor
        self.lap: tuple[float, float] | None = None  # the lap chosen, a stretch of the axis
        self.drag_from = 0.0
        self.drawn = None  # the line brought down to the width last drawn
        self.set_draw_func(_draw)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", _drag_begin)
        drag.connect("drag-update", _drag_update)
        self.add_controller(drag)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", _key_pressed)
        self.add_controller(keys)
        focus = Gtk.EventControllerFocus()
        focus.connect("enter", _redraw)
        focus.connect("leave", _redraw)
        self.add_controller(focus)
        properties = [Gtk.AccessibleProperty.LABEL, Gtk.AccessibleProperty.VALUE_MIN,
                      Gtk.AccessibleProperty.VALUE_MAX]
        values = [profile_accessible_name(profile.by), 0.0,
                  float(place_of(profile, profile.length))]
        if idle:
            properties.append(Gtk.AccessibleProperty.VALUE_TEXT)
            values.append(idle)
        self.update_property(properties, values)

    def place(self, record: int | None, announce: bool = True) -> None:
        """The cursor on `record` (None: no record there, a pause: no cursor drawn, "no
        reading"); its words to a screen reader and to the page; told as moved unless it came
        from elsewhere on the page (`announce` False: the chart's cursor, which must not come
        back)."""
        self.cursor = record
        self.queue_draw()
        text = self.reading()
        if record is None:
            self.update_property([Gtk.AccessibleProperty.VALUE_TEXT], [text])
        else:
            self.update_property(
                [Gtk.AccessibleProperty.VALUE_NOW, Gtk.AccessibleProperty.VALUE_TEXT],
                [float(place_of(self.profile, self.profile.along[record])), text])
        self.emit("reading", text)
        if announce and record is not None:
            self.emit("cursor-moved", self.profile.times[record])

    def show_time(self, seconds: float) -> None:
        """The cursor placed elsewhere on the page at the chart's time `seconds`: on the record
        of that time (none in a pause), not told back."""
        self.place(at_time(self.profile, seconds), announce=False)

    def show_lap(self, span: tuple[float, float] | None) -> None:
        """The lap chosen on the page (its start and end on the chart's time) as a band from its
        first record to its last; None, or a lap without a record here: none."""
        self.lap = None if span is None else lap_stretch(self.profile, *span)
        self.queue_draw()

    def reading(self) -> str:
        """The words of the cursor: "12.40 km · 431 m", "12.40 km · no reading" on a gap, "no
        reading" without a record."""
        return cursor_text(self.profile, self.cursor)
