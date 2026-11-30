"""The calendar of the year on the Activities page (gui/activities_year.py): a cell for each day
the journal knows, in the column of its week and the row of its weekday from Monday down, its
shade by how long the day's activities took (activity_year.Day.shade), hatched for a day whose
activities the device may have deleted unread; nothing for a day before the range, nor for one
after today without an activity. One strip of the year where it fits, else two half-years one
above the other: its width alone decides it, so that the page drawn again is the same. Above each
strip the months, under the calendar its legend and, beside it or above it, the reading of a day:
the day under the mouse, tapped, or chosen with the keys (a day up and down, a week left and
right, Home and End), ringed. A screen reader gets the same sentence. The words are in
gui/words.py.
Has: nothing of the window; the calendar keeps its day itself."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("PangoCairo", "1.0")

from gi.repository import Gdk, Graphene, Gtk, PangoCairo  # noqa: E402 - imports must follow

from openexpress.gui import words  # noqa: E402
from openexpress.gui.activities_since import rectangle  # noqa: E402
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
RING_SHADE = 0.9  # of the text's colour for the ring around the day read
RING_WIDTH = 2  # pixels of the ring, and how far from its cell it stands
# Pixels of the line under the calendar from which on the reading of a day may stand beside the
# legend; on a shorter one always above it, so that nothing moves from one day to the next.
BESIDE_FROM = 420
BOTTOM_GAP, BOTTOM_LINES = 12, 4  # pixels between the reading and the legend, and their lines
FOCUS_MARGIN = 6  # pixels of the frame of the keyboard's focus around the calendar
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

    def day_at(self, x: float, y: float) -> date | None:
        """The day whose cell (with the gap after it) is at a place of the calendar; None over
        the names, between the half-years and beside the year's days."""
        for n, (first, last) in enumerate(self.strips):
            row = (y - self.top(n) - self.names) // self.pitch
            if x < 0 or not 0 <= row <= 6:
                continue
            day = _monday(first) + timedelta(days=int(x // self.pitch) * 7 + int(row))
            if first <= day <= last:
                return day
        return None

    def month(self, month: int) -> tuple[int, int]:
        """The left and the top of a month's name: over the first week whole in the month, over
        the strip's first for its first month."""
        first = date(self.strips[0][0].year, month, 1)
        left, _top = self.place(first)
        strip = next(n for n, (_first, last) in enumerate(self.strips) if first <= last)
        if first.weekday() and first != self.strips[strip][0]:
            left += self.pitch
        return left, self.top(strip)


def _rounded(cr, x: float, y: float, size: float, radius: float | None = None) -> None:
    radius = max(2, size * 0.22) if radius is None else radius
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


def _at(controller, x: float, y: float) -> date | None:
    """The day with a cell at a place of the calendar under a controller; None for none."""
    calendar = controller.get_widget()
    day = calendar.geometry(calendar.get_width()).day_at(x, y)
    return day if day in calendar.days else None


def _pointed(controller, x: float, y: float) -> None:
    day = _at(controller, x, y)
    if day is not None:
        controller.get_widget().read(day)


def _pressed(gesture, _times: int, x: float, y: float) -> None:
    day = _at(gesture, x, y)
    if day is not None:
        calendar = gesture.get_widget()
        calendar.read(day)
        _take_focus(calendar)


def _take_focus(calendar) -> None:
    """The focus of a click, the page not scrolled to show the whole calendar as it is for the
    focus from the keyboard: the pointer would stand over another day, and that one be read."""
    page = calendar.get_ancestor(Gtk.Viewport)
    if page is None:
        calendar.grab_focus()
        return
    scrolls = page.get_scroll_to_focus()
    page.set_scroll_to_focus(False)
    calendar.grab_focus()
    page.set_scroll_to_focus(scrolls)


def _focused(controller) -> None:
    """The focus from the keyboard: the last day, when none was read yet."""
    calendar = controller.get_widget()
    if calendar.day is None and calendar.days:
        calendar.read(calendar.days[-1])
    calendar.queue_draw()


def _left(controller) -> None:
    controller.get_widget().queue_draw()


DAY, WEEK = timedelta(days=1), timedelta(days=7)
STEPS = {Gdk.KEY_Up: -DAY, Gdk.KEY_KP_Up: -DAY, Gdk.KEY_Down: DAY, Gdk.KEY_KP_Down: DAY,
         Gdk.KEY_Left: -WEEK, Gdk.KEY_KP_Left: -WEEK, Gdk.KEY_Right: WEEK,
         Gdk.KEY_KP_Right: WEEK}
ENDS = {Gdk.KEY_Home: 0, Gdk.KEY_KP_Home: 0, Gdk.KEY_End: -1, Gdk.KEY_KP_End: -1}
# With one of these held a key is the window's (Alt and an arrow the way back of its pages).
NOT_THE_CALENDAR_S = (Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.CONTROL_MASK
                      | Gdk.ModifierType.SUPER_MASK | Gdk.ModifierType.HYPER_MASK
                      | Gdk.ModifierType.META_MASK)


def _key_pressed(controller, keyval: int, _keycode: int, state) -> bool:
    """An arrow, Home or End: another day, or the same at an end (the key is taken all the
    same, so that an arrow never takes the focus away)."""
    if (keyval not in STEPS and keyval not in ENDS) or state & NOT_THE_CALENDAR_S:
        return False
    calendar = controller.get_widget()
    if keyval in ENDS:
        calendar.read(calendar.days[ENDS[keyval]])
    elif calendar.day is None:
        calendar.read(calendar.days[-1])
    else:
        day = calendar.day + STEPS[keyval]
        if day in calendar.days:
            calendar.read(day)
    return True


class Calendar(Gtk.Widget):
    """The cells of a year (`year`: activity_year.Year), with the months above them; the day
    read (`day`, None none yet) is ringed and said under it and to a screen reader. Its handlers
    reach it through their controller."""

    __gtype_name__ = "OpenExpressCalendar"

    def __init__(self, year):
        super().__init__(hexpand=True, focusable=True, accessible_role=Gtk.AccessibleRole.IMG)
        self.year = year
        self.days = self._drawn_days()
        self.day: date | None = None
        self.add_css_class("caption")
        self.update_property([Gtk.AccessibleProperty.LABEL], [words.calendar_name()])
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", _pointed)
        self.add_controller(motion)
        click = Gtk.GestureClick()
        click.connect("pressed", _pressed)
        self.add_controller(click)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", _key_pressed)
        self.add_controller(keys)
        focus = Gtk.EventControllerFocus()
        focus.connect("enter", _focused)
        focus.connect("leave", _left)
        self.add_controller(focus)

    def read(self, day: date) -> None:
        """The day read: ringed, its sentence under the calendar and to a screen reader."""
        if day == self.day:
            return
        self.day = day
        self.queue_draw()
        text = words.day_text(self.year, day)
        self.update_property([Gtk.AccessibleProperty.DESCRIPTION], [text])
        card = self.get_ancestor(CalendarCard)
        if card is not None:
            card.say(text)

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
        # The ring of a cell at an edge and the frame of the focus stand out of its bounds.
        cr = snapshot.append_cairo(Graphene.Rect().init(
            -FOCUS_MARGIN, -FOCUS_MARGIN, width + 2 * FOCUS_MARGIN, height + 2 * FOCUS_MARGIN))
        geometry = self.geometry(width)
        self._draw_months(cr, geometry)
        text, accent = self.get_color(), accent_colour()
        for day in self.days:
            x, y = geometry.place(day)
            if day in self.year.unknown:
                draw_unknown(cr, text, x, y, geometry.cell)
            else:
                found = self.year.days.get(day)
                draw_cell(cr, text, accent, x, y, geometry.cell, found.shade if found else 0)
        if self.day is not None:
            self._draw_ring(cr, geometry, text)
        if self.has_visible_focus():
            cr.set_source_rgba(accent.red, accent.green, accent.blue, 0.5)
            cr.set_line_width(2)
            cr.rectangle(1 - FOCUS_MARGIN, 1 - FOCUS_MARGIN, width + 2 * FOCUS_MARGIN - 2,
                         height + 2 * FOCUS_MARGIN - 2)
            cr.stroke()

    def _draw_ring(self, cr, geometry: Geometry, text) -> None:
        x, y = geometry.place(self.day)
        _rounded(cr, x - RING_WIDTH, y - RING_WIDTH, geometry.cell + 2 * RING_WIDTH,
                 max(2, geometry.cell * 0.22) + RING_WIDTH)
        cr.set_source_rgba(text.red, text.green, text.blue, RING_SHADE)
        cr.set_line_width(RING_WIDTH)
        cr.stroke()

    def _drawn_days(self) -> list[date]:
        """The days with a cell, in order: from the first the journal knows to the last, and
        those with an activity after it."""
        year = self.year
        return [*(year.first + timedelta(n) for n in range((year.last - year.first).days + 1)),
                *(day for day in year.days if day > year.last)]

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
    box = Gtk.Box(spacing=6)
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


class BottomLayout(Gtk.LayoutManager):
    """The line under the calendar: the reading of a day at its start (hidden until one is
    read), the legend at its end; beside each other where both fit and it is at least
    BESIDE_FROM wide, else the reading above the legend."""

    __gtype_name__ = "OpenExpressCalendarBottomLayout"

    @staticmethod
    def _parts(widget) -> tuple:
        """The reading (None while hidden) and the legend."""
        reading = widget.get_first_child()
        return (reading if reading.should_layout() else None), widget.get_last_child()

    @staticmethod
    def _wide(part) -> int:
        return part.measure(Gtk.Orientation.HORIZONTAL, -1)[1]

    @staticmethod
    def _tall(part, width: int) -> int:
        return part.measure(Gtk.Orientation.VERTICAL, width)[1]

    def _beside(self, reading, legend_, width: int) -> bool:
        return (width >= BESIDE_FROM
                and self._wide(reading) + BOTTOM_GAP + self._wide(legend_) <= width)

    def do_get_request_mode(self, widget):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, widget, orientation, for_size):
        reading, legend_ = self._parts(widget)
        parts = [p for p in (reading, legend_) if p is not None]
        if orientation == Gtk.Orientation.HORIZONTAL:
            least = max(p.measure(orientation, -1)[0] for p in parts)
            natural = sum(map(self._wide, parts)) + BOTTOM_GAP * (len(parts) - 1)
            return least, natural, -1, -1
        width = for_size if for_size >= 0 else 1 << 16
        tall = [self._tall(p, min(width, self._wide(p))) for p in parts]
        if reading is None or self._beside(reading, legend_, width):
            return max(tall), max(tall), -1, -1
        return sum(tall) + BOTTOM_LINES, sum(tall) + BOTTOM_LINES, -1, -1

    def do_allocate(self, widget, width, height, baseline):
        reading, legend_ = self._parts(widget)
        end = min(width, self._wide(legend_))
        tall = self._tall(legend_, end)
        if reading is None:
            legend_.size_allocate(rectangle(width - end, (height - tall) // 2, end, tall), -1)
            return
        said = min(width, self._wide(reading))
        line = self._tall(reading, said)
        if self._beside(reading, legend_, width):
            reading.size_allocate(rectangle(0, (height - line) // 2, said, line), -1)
            legend_.size_allocate(rectangle(width - end, (height - tall) // 2, end, tall), -1)
            return
        reading.size_allocate(rectangle(0, 0, said, line), -1)
        legend_.size_allocate(rectangle(width - end, line + BOTTOM_LINES, end, tall), -1)


class CalendarCard(Gtk.Box):
    """The card of the calendar: its cells, the reading of a day beside the legend (above it in
    a narrow card) and a sentence for each span of days not known."""

    __gtype_name__ = "OpenExpressCalendarCard"

    def __init__(self, year):
        super().__init__()
        self.add_css_class("card")
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=12,
                       margin_bottom=12, margin_start=12, margin_end=12)
        body.append(Calendar(year))
        self.reading = Gtk.Label(wrap=True, xalign=0, visible=False)
        self.reading.add_css_class("caption")
        bottom = Gtk.Box(hexpand=True)
        bottom.set_layout_manager(BottomLayout())
        bottom.append(self.reading)
        bottom.append(legend(bool(year.unknown)))
        body.append(bottom)
        for gap in year.gaps:
            body.append(_word(words.gap_days_text(gap)))
        self.append(body)

    def say(self, text: str) -> None:
        self.reading.set_label(text)
        self.reading.set_visible(True)


def card(year) -> Gtk.Widget:
    return CalendarCard(year)
