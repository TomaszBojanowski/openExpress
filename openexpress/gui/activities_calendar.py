"""The calendar of the year on the Activities page (gui/activities_year.py): a cell for each day
the journal knows, in the column of its week and the row of its weekday from Monday down, its
shade by how long the day's activities took (activity_year.Day.shade), hatched for a day whose
activities the device may have deleted unread; nothing for a day before the range nor after
today. One strip of the year where it fits, else two half-years one above the other: its width
alone decides it, so that the page drawn again is the same. Above each strip the months, under
the calendar its legend. The words are in gui/words.py.
Has: nothing of the window."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("PangoCairo", "1.0")

from gi.repository import Graphene, Gtk, PangoCairo  # noqa: E402 - imports must follow

from openexpress.gui import words  # noqa: E402
from openexpress.gui.activity_colours import accent_colour  # noqa: E402

PITCH = 10  # pixels from a cell of the strip of a whole year to the next
HALVES_PITCH = 7, 19  # the same of the half-years: at least and at most
WIDER_GAP_FROM = 14  # pixels of the pitch from which on cells stand a pixel further apart
HALVES_APART = 14  # pixels between the half-years
NAME_GAP = 4  # pixels under the names of the months, and between two of them at least
# The strength of the accent colour for each shade (activity_year.Day.shade 1 to 4), and of the
# text's colour for a day without an activity and for a hatched one's lines and edge.
STRENGTHS = 0.35, 0.55, 0.77, 1.0
NO_ACTIVITY = 0.08
HATCH, HATCH_EDGE = 0.45, 0.3
HATCH_STEP = 4  # pixels between the hatched cell's lines
MONTH_SHADE = 0.6
SWATCH = 12  # pixels of a cell of the legend
SWATCH_PITCH = 14


def _monday(day: date) -> date:
    return day - timedelta(day.weekday())


def _weeks(first: date, last: date) -> int:
    """How many weeks, from Monday on, hold the days from `first` to `last`."""
    return (_monday(last) - _monday(first)).days // 7 + 1


@dataclass(frozen=True)
class Geometry:
    """Where the cells of a year stand: its strips (the first and the last day of each), the
    pixels from a cell to the next and between them, and how tall the names above a strip are."""

    strips: tuple[tuple[date, date], ...]
    pitch: int
    gap: int
    names: int

    @classmethod
    def of(cls, year: int, width: int, names: int) -> Geometry:
        whole = ((date(year, 1, 1), date(year, 12, 31)),)
        if _weeks(*whole[0]) * PITCH - cls._gap(PITCH) <= width:
            return cls(whole, PITCH, cls._gap(PITCH), names)
        halves = ((date(year, 1, 1), date(year, 6, 30)), (date(year, 7, 1), date(year, 12, 31)))
        weeks = max(_weeks(*half) for half in halves)
        least, most = HALVES_PITCH
        pitch = max(least, min(most, width // weeks))
        # One pixel more when the gap after the last column is all that would not fit.
        if pitch < most and weeks * (pitch + 1) - cls._gap(pitch + 1) <= width:
            pitch += 1
        return cls(halves, pitch, cls._gap(pitch), names)

    @staticmethod
    def _gap(pitch: int) -> int:
        return 3 if pitch >= WIDER_GAP_FROM else 2

    @property
    def cell(self) -> int:
        return self.pitch - self.gap

    @property
    def width(self) -> int:
        return max(_weeks(*strip) for strip in self.strips) * self.pitch - self.gap

    @property
    def _strip_height(self) -> int:
        return self.names + 7 * self.pitch - self.gap

    @property
    def height(self) -> int:
        count = len(self.strips)
        return count * self._strip_height + (count - 1) * HALVES_APART

    def top(self, strip: int) -> int:
        """The top of the names above a strip."""
        return strip * (self._strip_height + HALVES_APART)

    def place(self, day: date) -> tuple[int, int]:
        """The left and the top of a day's cell."""
        strip = next(n for n, (_first, last) in enumerate(self.strips) if day <= last)
        column = (_monday(day) - _monday(self.strips[strip][0])).days // 7
        return column * self.pitch, (self.top(strip) + self.names
                                     + day.weekday() * self.pitch)

    def month(self, month: int) -> tuple[int, int]:
        """The left and the top of a month's name: over the first week whole in the month, over
        the strip's first for its first month."""
        first = date(self.strips[0][0].year, month, 1)
        left, _top = self.place(first)
        strip = next(n for n, (_first, last) in enumerate(self.strips) if first <= last)
        if first.weekday() and first != self.strips[strip][0]:
            left += self.pitch
        return left, self.top(strip)


def _rounded(cr, x: float, y: float, size: float) -> None:
    radius = max(2, size * 0.22)
    cr.new_sub_path()
    cr.arc(x + size - radius, y + radius, radius, -math.pi / 2, 0)
    cr.arc(x + size - radius, y + size - radius, radius, 0, math.pi / 2)
    cr.arc(x + radius, y + size - radius, radius, math.pi / 2, math.pi)
    cr.arc(x + radius, y + radius, radius, math.pi, 3 * math.pi / 2)
    cr.close_path()


def draw_cell(cr, text, accent, x: float, y: float, size: int, shade: int) -> None:
    """A cell of a known day: `shade` 0 without an activity, else by its time; `text`: the
    colour of the text around, `accent`: the accent colour."""
    _rounded(cr, x, y, size)
    if shade:
        cr.set_source_rgba(accent.red, accent.green, accent.blue, STRENGTHS[shade - 1])
    else:
        cr.set_source_rgba(text.red, text.green, text.blue, NO_ACTIVITY)
    cr.fill()


def draw_unknown(cr, text, x: float, y: float, size: int) -> None:
    """A hatched cell: a day whose activities the journal may not know."""
    cr.save()
    _rounded(cr, x, y, size)
    cr.clip()
    cr.set_source_rgba(text.red, text.green, text.blue, HATCH)
    cr.set_line_width(1)
    for k in range(-size, size + 1, HATCH_STEP):
        cr.move_to(x + k, y + size)
        cr.line_to(x + k + size, y)
    cr.stroke()
    cr.restore()
    _rounded(cr, x + 0.5, y + 0.5, size - 1)
    cr.set_source_rgba(text.red, text.green, text.blue, HATCH_EDGE)
    cr.set_line_width(1)
    cr.stroke()


class Calendar(Gtk.Widget):
    """The cells of a year (`year`: activity_year.Year), with the months above them."""

    __gtype_name__ = "OpenExpressCalendar"

    def __init__(self, year):
        super().__init__(hexpand=True, accessible_role=Gtk.AccessibleRole.IMG)
        self.year = year
        self.add_css_class("caption")
        self.update_property([Gtk.AccessibleProperty.LABEL], [words.calendar_name()])

    def _names_height(self) -> int:
        return self.create_pango_layout("Mg").get_pixel_size()[1] + NAME_GAP

    def geometry(self, width: int) -> Geometry:
        return Geometry.of(self.year.year, width, self._names_height())

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return (self.geometry(0).width, self.geometry(1 << 16).width, -1, -1)
        width = for_size if for_size >= 0 else 1 << 16
        tall = self.geometry(width).height
        return tall, tall, -1, -1

    def do_snapshot(self, snapshot) -> None:
        width, height = self.get_width(), self.get_height()
        if width <= 0 or height <= 0:
            return
        cr = snapshot.append_cairo(Graphene.Rect().init(0, 0, width, height))
        geometry = self.geometry(width)
        self._draw_months(cr, geometry)
        text, accent = self.get_color(), accent_colour()
        for day in self._drawn_days():
            x, y = geometry.place(day)
            if day in self.year.unknown:
                draw_unknown(cr, text, x, y, geometry.cell)
            else:
                found = self.year.days.get(day)
                draw_cell(cr, text, accent, x, y, geometry.cell, found.shade if found else 0)

    def _drawn_days(self):
        """The days with a cell: from the first the journal knows to the last, and those with an
        activity after it."""
        year = self.year
        for n in range((year.last - year.first).days + 1):
            yield year.first + timedelta(n)
        yield from (day for day in year.days if day > year.last)

    def _draw_months(self, cr, geometry: Geometry) -> None:
        text = self.get_color()
        cr.set_source_rgba(text.red, text.green, text.blue, MONTH_SHADE)
        end, strip_top = 0, -1  # where the name before ends, in its strip
        for month in range(1, 13):
            left, top = geometry.month(month)
            layout = self.create_pango_layout(words.month_name(month))
            wide = layout.get_pixel_size()[0]
            if top != strip_top:
                end, strip_top = -NAME_GAP, top
            left = min(left, geometry.width - wide)
            if left < end + NAME_GAP:
                continue  # a long translation: no room for it after the one before
            cr.move_to(left, top)
            PangoCairo.show_layout(cr, layout)
            end = left + wide


def _swatches(draw, count: int) -> Gtk.DrawingArea:
    """A row of `count` cells of the legend, each drawn by `draw(cr, area, x, n)`."""
    area = Gtk.DrawingArea(content_width=count * SWATCH_PITCH - (SWATCH_PITCH - SWATCH),
                           content_height=SWATCH, valign=Gtk.Align.CENTER,
                           accessible_role=Gtk.AccessibleRole.PRESENTATION)

    def draw_all(widget, cr, _width, _height):
        for n in range(count):
            draw(cr, widget, n * SWATCH_PITCH, n)

    area.set_draw_func(draw_all)
    return area


def _draw_shade(cr, area, x: int, n: int) -> None:
    draw_cell(cr, area.get_color(), accent_colour(), x, 0, SWATCH, n)


def _draw_unknown(cr, area, x: int, _n: int) -> None:
    draw_unknown(cr, area.get_color(), x, 0, SWATCH)


def _word(text: str) -> Gtk.Label:
    label = Gtk.Label(label=text, wrap=True, xalign=0)
    label.add_css_class("caption")
    label.add_css_class("dim-label")
    return label


def legend(unknown: bool) -> Gtk.Widget:
    """The legend under the calendar: the shades from less to more and, with days not known
    (`unknown`), the hatched cell."""
    box = Gtk.Box(spacing=6, halign=Gtk.Align.END)
    if unknown:
        box.append(_swatches(_draw_unknown, 1))
        not_known = _word(words.unknown_days_name())
        not_known.set_margin_end(10)
        box.append(not_known)
    less, more = words.legend_ends()
    box.append(_word(less))
    box.append(_swatches(_draw_shade, 1 + len(STRENGTHS)))
    box.append(_word(more))
    return box


def card(year) -> Gtk.Widget:
    """The card of the calendar: its cells, its legend and a sentence for each span of days not
    known."""
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=12,
                   margin_bottom=12, margin_start=12, margin_end=12)
    body.append(Calendar(year))
    body.append(legend(bool(year.unknown)))
    for gap in year.gaps:
        said = _word(words.gap_days_text(gap))
        body.append(said)
    found = Gtk.Box()
    found.add_css_class("card")
    found.append(body)
    return found
