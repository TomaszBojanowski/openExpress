"""The colours of an activity's track by a series of its records (heart rate, elevation, pace
or speed), chosen with its buttons in the legend under the map (the first series at first, the
one chosen kept in gui.json for the next pages: a pace and a speed are one choice), and the
switch in that legend that turns them on and off (on at first, kept in gui.json).

The scale runs from blue (low; for a pace, slow) through purple to red-orange (high; for a pace,
fast), over the activity's own range: from its 5th to its 95th percentile, a value beyond an end
in the colour of that end. Its colours are steps of OKLCH, their lightness rising from 0.58 to
0.675: each stands out at 3:1 at least from the map without tiles, the window's background in
the light style (#fafafb) and in the dark one (#222226); on the tiles a dark edge under the
track does it. It has no green and no yellow; still, with deuteranopia or protanopia its blue
and its purple look alike, and its order is seen by its lightness and said by the legend. A
point where the series has no value is grey. The numbers need no screen.
The chart's line and cursor, the cursor's marker on the map and the bars of the training effect
are in one accent colour (accent_colour).
Has: no attribute of the window; the map keeps its legend (gui/activity_map.py)."""
from __future__ import annotations

import bisect
import math
from typing import ClassVar

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, GObject, Gtk, Pango  # noqa: E402 - imports must follow gi.require_version

from openexpress.gui.activity_zones import rounded_bar  # noqa: E402
from openexpress.gui.gui_settings import load_gui_settings, update_gui_settings  # noqa: E402
from openexpress.gui.palette import GREY, rgba  # noqa: E402
from openexpress.gui.words import (  # noqa: E402
    PACES,
    chart_series_name,
    chart_value_text,
    colours_text,
    track_colour_text,
)

SETTING = "track_colours"  # in gui.json: the switch under the map (on when not there)
SERIES_SETTING = "track_colour_series"  # in gui.json: the series chosen under the map
# The choice kept of each series: a pace or a speed is the same choice, as a sport has one.
CHOICES = {"heart rate": "heart rate", "elevation": "elevation", "pace": "speed",
           "swim pace": "speed", "speed": "speed"}
STEPS = 64  # colours of the scale
PERCENTILES = 0.05, 0.95  # at the ends of the scale
EDGE = "#241f31"  # the dark edge under a coloured track
NO_VALUE = GREY  # where the series has no value
LEGEND_WIDTH = 96  # pixels of the scale in the legend
LEGEND_HEIGHT = 8
# libadwaita's blue for a line on the window (its accent colour in 1.5, which has no other), in
# the light style and in the dark one
LINE_BLUE = {False: "#1c71d8", True: "#78aeed"}


def accent_colour() -> Gdk.RGBA:
    """The desktop's accent colour in the shade for a line or a mark on the window's background
    (libadwaita's standalone one from 1.6), else libadwaita's blue; each as the window's style
    has it."""
    manager = Adw.StyleManager.get_default()
    if hasattr(Adw, "AccentColor"):
        return Adw.AccentColor.to_standalone_rgba(manager.get_accent_color(), manager.get_dark())
    return rgba(LINE_BLUE[manager.get_dark()])


def high_contrast() -> bool:
    """Whether the desktop asks for high contrast (libadwaita's style manager): the lines of the
    chart and of the elevation profile are drawn thicker, their words in the full colour of the
    text."""
    return Adw.StyleManager.get_default().get_high_contrast()


def _srgb(linear: float) -> float:
    linear = min(1.0, max(0.0, linear))
    return 12.92 * linear if linear <= 0.0031308 else 1.055 * linear ** (1 / 2.4) - 0.055


def _oklch(lightness: float, chroma: float, hue: float) -> str:
    """A colour of OKLCH as "#rrggbb", its chroma brought down until it is one of sRGB."""
    while True:
        a, b = chroma * math.cos(math.radians(hue)), chroma * math.sin(math.radians(hue))
        lms = ((lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3,
               (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3,
               (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3)
        rgb = (4.0767416621 * lms[0] - 3.3077115913 * lms[1] + 0.2309699292 * lms[2],
               -1.2684380046 * lms[0] + 2.6097574011 * lms[1] - 0.3413193965 * lms[2],
               -0.0041960863 * lms[0] - 0.7034186147 * lms[1] + 1.7076147010 * lms[2])
        if all(-1e-4 <= c <= 1 + 1e-4 for c in rgb) or chroma <= 0:
            return "#" + "".join(f"{round(_srgb(c) * 255):02x}" for c in rgb)
        chroma -= 0.002


def scale_colour(share: float) -> str:
    """The colour of the scale at `share` (0: low, blue; 1: high, red-orange)."""
    share = min(1.0, max(0.0, share))
    return _oklch(0.58 + 0.095 * share, 0.17 + 0.03 * share, (250 + 150 * share) % 360)


SCALE = tuple(scale_colour(i / (STEPS - 1)) for i in range(STEPS))


def scale_ends(series) -> tuple[float, float] | None:
    """The values at the low and the high end of the scale: the series' 5th and 95th
    percentile; for a pace the other way round (the slow end is low). None without values."""
    found = sorted(v for v in series.values if v is not None)
    if not found:
        return None
    low, high = (found[round(share * (len(found) - 1))] for share in PERCENTILES)
    return (high, low) if series.kind in PACES else (low, high)


def point_colours(times, series) -> list[str] | None:
    """The colour of each point of the track at these times (the chart's): that of the
    record at its time or the last one before it; grey where it has no value. None: a series
    without values, no colours."""
    ends = scale_ends(series)
    if ends is None:
        return None
    low, high = ends
    out = []
    for at in times:
        i = max(0, bisect.bisect_right(series.times, at) - 1)
        value = series.values[i]
        if value is None:
            out.append(NO_VALUE)
            continue
        share = 0.5 if high == low else (value - low) / (high - low)
        out.append(SCALE[round(min(1.0, max(0.0, share)) * (STEPS - 1))])
    return out


def colours_on() -> bool:
    """Whether the track is coloured: the switch under the map, on until turned off."""
    return load_gui_settings().get(SETTING) is not False


def set_colours(on: bool) -> None:
    update_gui_settings(**{SETTING: bool(on)})


def chosen_series(series):
    """Of the series a track can be coloured by (in the chart's order), the one of the choice
    made under a map before (kept in gui.json), else the first; None without any."""
    if not series:
        return None
    kept = load_gui_settings().get(SERIES_SETTING)
    return next((s for s in series if CHOICES[s.kind] == kept), series[0])


def choose_series(kind: str) -> None:
    """The series of this kind chosen under a map: kept for the next pages."""
    update_gui_settings(**{SERIES_SETTING: CHOICES[kind]})


def _draw_scale(_area, cr, width: int, height: int) -> None:
    gradient = cairo.LinearGradient(0, 0, width, 0)
    for i, colour in enumerate(SCALE):
        stop = rgba(colour)
        gradient.add_color_stop_rgb(i / (STEPS - 1), stop.red, stop.green, stop.blue)
    rounded_bar(cr, width, height)
    cr.set_source(gradient)
    cr.fill()


class PlainFlow(Gtk.FlowBox):
    """A FlowBox whose focus goes through the widgets in it as through a box: Tab leaves it after
    the last of them (a FlowBox keeps the focus there when the child after it takes none)."""

    __gtype_name__ = "OpenExpressPlainFlow"

    def do_focus(self, direction):
        return Gtk.Widget.do_focus(self, direction)


def plain_flow(per_line: int = 2, **props) -> Gtk.FlowBox:
    """One to `per_line` children a line, nothing selected and no background under the pointer:
    only the buttons in it have one (PlainFlow)."""
    flow = PlainFlow(selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=1,
                     max_children_per_line=per_line, **props)
    flow.add_css_class("oe-plain")
    return flow


class SideBySideOrStacked(Gtk.LayoutManager):
    """The linked buttons of a box side by side at their natural width while they all fit, else
    one under the other, as wide as the widest of them, in the same order (the box then has the
    look of a vertical box, linked as one)."""

    __gtype_name__ = "OpenExpressSideBySideOrStacked"

    @staticmethod
    def _buttons(widget) -> list:
        found, child = [], widget.get_first_child()
        while child is not None:
            if child.should_layout():
                found.append(child)
            child = child.get_next_sibling()
        return found

    @staticmethod
    def side_by_side(buttons, width: int) -> bool:
        """Whether the buttons go side by side at `width` (-1: any)."""
        return width < 0 or sum(b.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
                                for b in buttons) <= width

    def do_get_request_mode(self, widget):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, widget, orientation, for_size):
        buttons = self._buttons(widget)
        if not buttons:
            return 0, 0, -1, -1
        sizes = [b.measure(orientation, -1)[:2] for b in buttons]
        if orientation == Gtk.Orientation.HORIZONTAL:  # at least one under the other
            return max(s[0] for s in sizes), sum(s[1] for s in sizes), -1, -1
        if self.side_by_side(buttons, for_size):
            return max(s[0] for s in sizes), max(s[1] for s in sizes), -1, -1
        return sum(s[0] for s in sizes), sum(s[1] for s in sizes), -1, -1

    def do_allocate(self, widget, width, height, baseline):
        buttons = self._buttons(widget)
        if not buttons:
            return
        beside = self.side_by_side(buttons, width)
        if widget.has_css_class("horizontal") is not beside:  # as Gtk.Box marks its orientation
            widget.remove_css_class("vertical" if beside else "horizontal")
            widget.add_css_class("horizontal" if beside else "vertical")
            # A token of GTK's, read as an int.
            widget.update_property([Gtk.AccessibleProperty.ORIENTATION],
                                   [int(Gtk.Orientation.HORIZONTAL if beside
                                        else Gtk.Orientation.VERTICAL)])
        mirrored = widget.get_direction() == Gtk.TextDirection.RTL
        widths = [b.measure(Gtk.Orientation.HORIZONTAL, -1)[1] for b in buttons]
        if beside:
            x = 0
            for button, w in zip(buttons, widths, strict=True):
                button.size_allocate(_rectangle(width - x - w if mirrored else x, 0, w, height),
                                     -1)
                x += w
            return
        w, y = min(width, max(widths)), 0
        for button in buttons:
            tall = button.measure(Gtk.Orientation.VERTICAL, w)[1]
            button.size_allocate(_rectangle(width - w if mirrored else 0, y, w, tall), -1)
            y += tall


def _rectangle(x: int, y: int, width: int, height: int) -> Gdk.Rectangle:
    found = Gdk.Rectangle()
    found.x, found.y, found.width, found.height = x, y, width, height
    return found


class SteadyLabel(Gtk.Label):
    """A label whose natural width is that of the widest words it may show (`room`, set by its
    owner), so that new words never change where the widgets beside it go (a value beside a
    switch while it fits, under it when not: never one and then the other as it changes)."""

    __gtype_name__ = "OpenExpressSteadyLabel"

    def __init__(self, **props):
        super().__init__(**props)
        self.room: tuple[str, ...] = ()

    def do_measure(self, orientation, for_size):
        least, natural, least_base, natural_base = Gtk.Label.do_measure(self, orientation,
                                                                        for_size)
        if orientation == Gtk.Orientation.HORIZONTAL:
            for text in self.room:  # measured in the label's own font, as it is drawn
                natural = max(natural, self.create_pango_layout(text).get_pixel_size()[0] + 1)
            # A width has no baseline: GTK leaves it unset across and warns of any other.
            return least, natural, -1, -1
        return least, natural, least_base, natural_base


class SteadyWrapLabel(SteadyLabel):
    """A SteadyLabel that wraps: also as tall as the tallest of the words it may show, wrapped at
    the width it is given, so that other words never change the height of what holds it."""

    __gtype_name__ = "OpenExpressSteadyWrapLabel"

    def do_measure(self, orientation, for_size):
        least, natural, least_base, natural_base = SteadyLabel.do_measure(self, orientation,
                                                                          for_size)
        if orientation == Gtk.Orientation.VERTICAL and for_size > 0 and self.room:
            for text in self.room:
                layout = self.create_pango_layout(text)
                layout.set_width(for_size * Pango.SCALE)
                layout.set_wrap(Pango.WrapMode.WORD_CHAR)
                tall = layout.get_pixel_size()[1]
                least, natural = max(least, tall), max(natural, tall)
            # Its height is that of other words too: no baseline of its own.
            return least, natural, -1, -1
        return least, natural, least_base, natural_base


def _series_toggled(button) -> None:
    """A button of a series pressed (the one it lets go of says nothing): told by the legend."""
    if button.get_active():
        legend = button.get_ancestor(TrackLegend)
        if legend is not None:
            legend.emit("series-chosen", button.kind)


class TrackLegend(Gtk.Box):
    """Under the map: the buttons of the series that can colour the track, one pressed (none
    for a single series), what colours it and the values of the scale's ends, its unit with them
    ("[Heart rate | Elevation | Pace]  Track colour: heart rate  96 bpm ▬ 122 bpm"), and the switch
    "Colours"; its switch alone while the colours are off. Hidden without a series. In a narrow
    window the name goes under the buttons, the ends under it and the switch under them, and the
    buttons go one under the other when they have no room side by side. The
    name and the ends take the room of the widest words of every series offered (set_room), so
    that another series chosen never moves what is under the map. A screen reader has the
    buttons as a group named by the words of what colours the track."""

    __gtype_name__ = "OpenExpressTrackLegend"
    # A button of a series pressed, of this kind (the map colours the track by it).
    __gsignals__: ClassVar[dict] = {
        "series-chosen": (GObject.SignalFlags.RUN_FIRST, None, (str,))}

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, visible=False)
        self.name = SteadyWrapLabel(xalign=0, wrap=True)
        self.buttons = Gtk.Box(valign=Gtk.Align.CENTER, accessible_role=Gtk.AccessibleRole.GROUP)
        self.buttons.set_layout_manager(SideBySideOrStacked())
        self.buttons.add_css_class("linked")
        self.buttons.update_relation([Gtk.AccessibleRelation.LABELLED_BY],
                                     [Gtk.AccessibleList.new_from_list([self.name])])
        self.low, self.high = (SteadyLabel(css_classes=["caption", "numeric"])
                               for _side in range(2))
        ends = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        bar = Gtk.DrawingArea(content_width=LEGEND_WIDTH, content_height=LEGEND_HEIGHT,
                              valign=Gtk.Align.CENTER,
                              accessible_role=Gtk.AccessibleRole.PRESENTATION)
        bar.set_draw_func(_draw_scale)
        for widget in (self.low, bar, self.high):
            ends.append(widget)
        # The buttons, the name and the ends packed to the left, each under the one before when
        # narrow.
        self.scale = plain_flow(3, column_spacing=10, row_spacing=4, halign=Gtk.Align.START,
                                valign=Gtk.Align.CENTER)
        self.choices = Gtk.FlowBoxChild(child=self.buttons, focusable=False, visible=False)
        self.scale.append(self.choices)
        for widget in (self.name, ends):
            self.scale.append(Gtk.FlowBoxChild(child=widget, focusable=False))
        label = Gtk.Label(label=colours_text())
        self.switch = Gtk.Switch(active=colours_on(), valign=Gtk.Align.CENTER)
        self.switch.update_property([Gtk.AccessibleProperty.LABEL], [colours_text()])
        right = Gtk.Box(spacing=8, halign=Gtk.Align.END, valign=Gtk.Align.CENTER)
        right.append(label)
        right.append(self.switch)
        row = plain_flow(column_spacing=12, row_spacing=6)
        row.append(Gtk.FlowBoxChild(child=self.scale, focusable=False, hexpand=True))
        row.append(Gtk.FlowBoxChild(child=right, focusable=False))
        self.append(row)

    def set_room(self, offered) -> None:
        """The room of the words of every series offered (its name and the two ends of its
        scale), taken whichever of them is chosen."""
        self.name.room = tuple(track_colour_text(s.kind) for s in offered)
        self.low.room = self.high.room = tuple(
            chart_value_text(s.kind, end, s.units) for s in offered for end in scale_ends(s) or ())
        for label in (self.name, self.low, self.high):
            label.queue_resize()

    def show_series(self, series, on: bool) -> None:
        """The series that colours the track (None: none, the legend hidden), the colours on
        or off."""
        ends = scale_ends(series) if series is not None else None
        self.set_visible(ends is not None)
        if ends is None:
            return
        self.name.set_label(track_colour_text(series.kind))
        self.low.set_label(chart_value_text(series.kind, ends[0], series.units))
        self.high.set_label(chart_value_text(series.kind, ends[1], series.units))
        self.scale.set_visible(on)

    def show_choices(self, kinds, chosen: str | None) -> None:
        """The buttons of the series of these kinds, the one of `chosen` pressed; none for one
        series or none."""
        while (child := self.buttons.get_first_child()) is not None:
            self.buttons.remove(child)
        first = None
        for kind in kinds if len(kinds) > 1 else ():
            button = Gtk.ToggleButton(label=chart_series_name(kind), active=kind == chosen)
            button.kind = kind
            if first is None:
                first = button
            else:
                button.set_group(first)
            button.connect("toggled", _series_toggled)
            self.buttons.append(button)
        self.choices.set_visible(first is not None)

    def press(self, kind: str | None) -> None:
        """The button of this series pressed again, told to no one (a choice put back)."""
        button = self.buttons.get_first_child()
        while button is not None:
            button.handler_block_by_func(_series_toggled)
            if button.kind == kind:
                button.set_active(True)
            button = button.get_next_sibling()
        button = self.buttons.get_first_child()
        while button is not None:
            button.handler_unblock_by_func(_series_toggled)
            button = button.get_next_sibling()
