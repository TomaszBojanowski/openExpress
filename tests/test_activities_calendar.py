"""The calendar of the year on the Activities page (gui/activities_calendar.py), checked on what
it draws: a cell for each day known, in the column of its week and the row of its day from
Monday down, none before the range nor after today; its shade by the day's time, as the legend
shows the shades; the hatched days; one strip or two half-years by its width alone; the names of
the months; the legend and the sentences under it; and what it says of a day the mouse, a tap
or the keys choose, to the eye and to a screen reader. Made-up days only."""

import contextlib
import itertools
from collections import Counter
from datetime import date, datetime, timedelta

import pytest
from fakes import (
    ACCENTS,
    NON_TEXT_CONTRAST,
    accent_drawn,
    colours_of,
    contrast,
    descendants,
    in_language,
    iterate,
    journal_activity,
    journal_connection,
    journal_of,
    program_style,
)

from openexpress import activity_year

pytestmark = pytest.mark.needs_display

CARD = {False: "#ffffff", True: "#36363a"}  # a card of libadwaita, in the light style and dark
PAGE = {False: "#fafafb", True: "#222226"}  # the window under it, which its card lets through
WIDE, NARROW = 537, 312  # the calendar in a wide window's card and in the narrowest window's
TODAY = date(2026, 11, 26)
NAMES = {"en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov",
                "Dec"],
         "pl": ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis",
                "gru"]}


def start(day: date, hour: int = 12) -> datetime:
    return datetime(day.year, day.month, day.day, hour, 0)


def a_year(*days: tuple[date, float], oldest: date = date(2025, 3, 1), today: date = TODAY,
           gap: tuple[date, date] | None = None, year: int | None = None,
           gaps: tuple[tuple[date, date], ...] = ()):
    """A made-up year as the journal gives it: the activities of `days` (a day and its seconds),
    the oldest the first connection held of `oldest`; `gap` (or `gaps`, in order): the day of
    the newest activity at a connection and of the oldest at the next one."""
    lines = [journal_activity(f"{n}.fit", start(day, 6 + n % 12), timer_time=seconds)
             for n, (day, seconds) in enumerate(days)]
    lines.append(journal_activity("oldest.fit", start(oldest)))
    edges = [day for of in ((gap,) if gap else gaps) for day in of]
    lines += [journal_activity(f"gap-{n}.fit", start(day)) for n, day in enumerate(edges)]
    ends = [oldest, *edges, today]
    held = list(zip(ends[::2], ends[1::2], strict=True))
    connections = [journal_connection(datetime(2026, 1, 1 + n), f"{n}",
                                      int(start(a).timestamp()), int(start(b).timestamp()))
                   for n, (a, b) in enumerate(held)]
    return activity_year.of_journal(journal_of(lines, connections), year or today.year, today)


def every_day(first: date, last: date) -> list[date]:
    return [first + timedelta(n) for n in range((last - first).days + 1)]


def in_a_window(child, width: int):
    """`child` in a presented window under a button that has the focus, as something above the
    calendar on the page has it."""
    from gi.repository import Gtk

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    button = Gtk.Button(label="made up")
    box.append(button)
    box.append(child)
    toplevel = Gtk.Window(child=box, default_width=width, default_height=560)
    button.grab_focus()
    toplevel.present()
    iterate(0.2)
    return toplevel


@contextlib.contextmanager
def drawn(year, width: int = WIDE, dark: bool = False):
    """The calendar of `year` in a presented window, `width` px wide, on a card's background, and
    its pixels (by rows)."""
    from gi.repository import Adw, Gtk

    from openexpress.gui.activities_calendar import Calendar

    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT)
    program_style()
    calendar = Calendar(year)
    holder = Adw.Clamp(child=calendar, maximum_size=width, tightening_threshold=width,
                       valign=Gtk.Align.START)
    toplevel = in_a_window(holder, width + 40)
    try:
        yield calendar, colours_of(calendar, CARD[dark])
    finally:
        toplevel.destroy()
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)


def hex_of(pixel) -> str:
    return "#" + "".join(f"{c:02x}" for c in pixel)


def blobs(pixels, background: str) -> list[tuple[int, int, int, int]]:
    """The box (left, top, right, bottom) of each patch of touching pixels that are not the
    background."""
    under = tuple(int(background[i:i + 2], 16) for i in (1, 3, 5))
    height, width = len(pixels), len(pixels[0])
    seen, found = set(), []
    for y0 in range(height):
        for x0 in range(width):
            if (x0, y0) in seen or pixels[y0][x0] == under:
                continue
            todo, box = [(x0, y0)], [x0, y0, x0, y0]
            seen.add((x0, y0))
            while todo:
                x, y = todo.pop()
                box = [min(box[0], x), min(box[1], y), max(box[2], x), max(box[3], y)]
                for at in ((x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)):
                    if (0 <= at[0] < width and 0 <= at[1] < height and at not in seen
                            and pixels[at[1]][at[0]] != under):
                        seen.add(at)
                        todo.append(at)
            found.append((box[0], box[1], box[2] + 1, box[3] + 1))
    return found


class Seen:
    """What the pixels of a calendar show: its cells, in the columns and rows they stand in, the
    strips they are in (a row of names above each), and the names."""

    def __init__(self, pixels, background: str):
        self.pixels, self.background = pixels, background
        boxes = blobs(pixels, background)
        # Every cell is a square of one size: the most frequent one.
        sizes = Counter((r - x, b - y) for x, y, r, b in boxes if r - x == b - y)
        (self.size, _), _count = sizes.most_common(1)[0]
        self.cells = [box for box in boxes
                      if (box[2] - box[0], box[3] - box[1]) == (self.size, self.size)]
        lefts = sorted({x for x, *_rest in self.cells})
        self.pitch = min(b - a for a, b in itertools.pairwise(lefts))
        tops = sorted({y for _x, y, *_rest in self.cells})
        self.strips = [[tops[0]]]
        for top in tops[1:]:
            if top - self.strips[-1][-1] > 2 * self.pitch:
                self.strips.append([])
            self.strips[-1].append(top)
        self.text = [box for box in boxes if box not in self.cells]

    def places(self) -> dict[tuple[int, int, int], tuple[int, int, int, int]]:
        """The cells by strip, column (from the calendar's start) and row (from the strip's
        top; its rows are known when all seven are drawn)."""
        found = {}
        for box in self.cells:
            strip = next(n for n, rows in enumerate(self.strips) if box[1] in rows)
            row, off = divmod(box[1] - self.strips[strip][0], self.pitch)
            column, aside = divmod(box[0], self.pitch)
            assert (off, aside) == (0, 0), box
            found[strip, column, row] = box
        assert len(found) == len(self.cells)  # no two in one place
        return found

    def middle(self, box) -> tuple[int, int, int]:
        return self.pixels[(box[1] + box[3]) // 2][(box[0] + box[2]) // 2]

    def colours_in(self, box) -> set:
        return {self.pixels[y][x] for y in range(box[1] + 2, box[3] - 2)
                for x in range(box[0] + 2, box[2] - 2)}

    def names(self) -> list[list[tuple[int, int]]]:
        """The spans (left, right) of the names above each strip, left to right: letters closer
        than 4 px are of one name."""
        found = []
        for rows in self.strips:
            above = sorted((x, r) for x, y, r, b in self.text
                           if rows[0] - 30 <= y and b <= rows[0])
            spans: list[list[int]] = []
            for left, right in above:
                if spans and left - spans[-1][1] < 4:
                    spans[-1][1] = max(spans[-1][1], right)
                else:
                    spans.append([left, right])
            found.append([tuple(s) for s in spans])
        return found


def week(day: date, first: date) -> int:
    """How many weeks, from Monday on, `day` is after the week of `first`."""
    monday = first - timedelta(first.weekday())
    return (day - monday).days // 7


def expected(days, halves: bool) -> set[tuple[int, int, int]]:
    found = set()
    for day in days:
        second = halves and day.month > 6
        first = date(day.year, 7 if second else 1, 1)
        found.add((1 if second else 0, week(day, first), day.weekday()))
    return found


# --- which cells, and where ----------------------------------------------------------------------

@pytest.mark.parametrize("width", [WIDE, NARROW])
def test_a_cell_for_each_day_to_today_in_its_week_and_weekday(width):
    """From the first of January to today, Monday on top; nothing for a day after today."""
    with drawn(a_year((date(2026, 5, 1), 3600.0)), width) as (_calendar, pixels):
        seen = Seen(pixels, CARD[False])
        days = every_day(date(2026, 1, 1), TODAY)
        assert len(seen.cells) == len(days) == 330
        assert set(seen.places()) == expected(days, halves=width == NARROW)
        assert len(seen.strips) == (2 if width == NARROW else 1)


@pytest.mark.parametrize("width", [WIDE, NARROW])
def test_nothing_is_drawn_before_the_range(width):
    """Known from 2 March (a Monday), drawn from there; the columns are the year's all the
    same."""
    first = date(2026, 3, 2)
    with drawn(a_year(oldest=first), width) as (_calendar, pixels):
        seen = Seen(pixels, CARD[False])
        assert set(seen.places()) == expected(every_day(first, TODAY), halves=width == NARROW)


def test_a_year_gone_by_to_its_last_day():
    year = a_year(today=date(2027, 1, 9), year=2026)
    with drawn(year) as (_calendar, pixels):
        seen = Seen(pixels, CARD[False])
        assert set(seen.places()) == expected(
            every_day(date(2026, 1, 1), date(2026, 12, 31)), halves=False)
        assert len(seen.cells) == 365


def test_an_activity_of_tomorrow_has_its_cell():
    """Recorded to the east: its day, and no other after today."""
    tomorrow = TODAY + timedelta(1)
    with drawn(a_year((tomorrow, 3600.0))) as (_calendar, pixels):
        seen = Seen(pixels, CARD[False])
        assert set(seen.places()) == expected(every_day(date(2026, 1, 1), tomorrow), False)
    in_a_week = TODAY + timedelta(7)
    with drawn(a_year((in_a_week, 3600.0))) as (_calendar, pixels):
        seen = Seen(pixels, CARD[False])
        assert set(seen.places()) == expected(
            [*every_day(date(2026, 1, 1), TODAY), in_a_week], False)


# --- the shades ------------------------------------------------------------------------------------

TIMES = [(date(2026, 3, 2), 60), (date(2026, 3, 3), 29 * 60 + 59), (date(2026, 3, 4), 30 * 60),
         (date(2026, 3, 5), 59 * 60 + 59), (date(2026, 3, 6), 3600),
         (date(2026, 3, 9), 2 * 3600 - 1), (date(2026, 3, 10), 2 * 3600),
         (date(2026, 3, 11), 9 * 3600)]
SHADES = [1, 1, 2, 2, 3, 3, 4, 4]  # of the legend's cells, from "Less" on 0


@contextlib.contextmanager
def legend_drawn(dark: bool, unknown: bool = False):
    """The colours in the middle of the legend's cells, left to right, as it draws them."""
    from gi.repository import Adw, Gtk

    from openexpress.gui import activities_calendar

    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT)
    program_style()
    legend = activities_calendar.legend(unknown)
    legend.set_halign(Gtk.Align.START)
    legend.set_valign(Gtk.Align.START)
    toplevel = Gtk.Window(child=legend, default_width=500, default_height=80)
    toplevel.present()
    iterate(0.2)
    try:
        yield legend
    finally:
        toplevel.destroy()
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)


def swatches(legend, dark: bool) -> list[tuple[int, int, int]]:
    """The colour in the middle of each square cell of the legend."""
    from gi.repository import Gtk

    found = []
    for area in (w for w in descendants(legend) if isinstance(w, Gtk.DrawingArea)):
        pixels = colours_of(area, CARD[dark])
        for left, top, right, bottom in sorted(blobs(pixels, CARD[dark])):
            found.append(pixels[(top + bottom) // 2][(left + right) // 2])
    return found


@pytest.mark.parametrize("dark", [False, True])
def test_the_shade_of_a_day_is_the_legend_s_for_its_time(dark):
    """From half an hour, an hour and two hours on the next shade; no activity the first of
    the legend."""
    with legend_drawn(dark) as legend:
        scale = swatches(legend, dark)
    assert len(scale) == len(set(scale)) == 5
    with drawn(a_year(*TIMES), dark=dark) as (_calendar, pixels):
        seen = Seen(pixels, CARD[dark])
        places = seen.places()

        def colour(day):
            return seen.middle(places[0, week(day, date(2026, 1, 1)), day.weekday()])
        assert [scale.index(colour(day)) for day, _seconds in TIMES] == SHADES
        assert colour(date(2026, 3, 12)) == scale[0]  # no activity


def test_two_activities_of_a_day_make_one_shade():
    day = date(2026, 6, 14)
    with legend_drawn(False) as legend:
        scale = swatches(legend, False)
    with drawn(a_year((day, 1200.0), (day, 1200.0))) as (_calendar, pixels):
        seen = Seen(pixels, CARD[False])
        place = seen.places()[0, week(day, date(2026, 1, 1)), day.weekday()]
        assert scale.index(seen.middle(place)) == 2  # 40 minutes


@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize("accent", ["BLUE", "TEAL", "GREEN", "YELLOW", "ORANGE", "RED", "PINK",
                                    "PURPLE", "SLATE"])
def test_neighbouring_shades_tell_apart_in_each_accent_colour(in_the_window, accent, dark):
    """The desktop's accent colours, in both styles: each shade of the legend 1.3 : 1 at least
    from the next one, as drawn on a card."""
    from gi.repository import Adw

    if not hasattr(Adw, "AccentColor"):
        pytest.skip("libadwaita before 1.6 has one accent colour")
    colour = Adw.AccentColor.to_standalone_rgba(getattr(Adw.AccentColor, accent), dark)
    in_the_window("accent_colour", lambda: colour)
    with legend_drawn(dark) as legend:
        scale = [hex_of(c) for c in swatches(legend, dark)]
    found = [round(contrast(a, b), 2) for a, b in itertools.pairwise(scale)]
    assert len(found) == 4 and min(found) >= 1.3, found


# --- the days not known ----------------------------------------------------------------------------

@pytest.mark.parametrize("width", [WIDE, NARROW])
@pytest.mark.parametrize("dark", [False, True])
def test_the_days_not_known_are_hatched(width, dark):
    """Between the newest activity at one connection and the oldest at the next: hatched, the
    background seen between the lines, unlike a day without an activity or any shade; a day
    of them with an activity has its shade."""
    inside = date(2026, 7, 1)
    year = a_year((inside, 3 * 3600.0), gap=(date(2026, 6, 23), date(2026, 7, 13)))
    with drawn(year, width, dark) as (_calendar, pixels):
        seen = Seen(pixels, CARD[dark])
        places = seen.places()
        halves = width == NARROW
        assert set(places) == expected(every_day(date(2026, 1, 1), TODAY), halves)

        def box(day):
            (place,) = expected([day], halves)
            return places[place]
        unknown = [d for d in every_day(date(2026, 6, 24), date(2026, 7, 12)) if d != inside]
        under = tuple(int(CARD[dark][i:i + 2], 16) for i in (1, 3, 5))
        for day in unknown:
            colours = seen.colours_in(box(day))
            assert under in colours and len(colours) > 1, day
        for day in (inside, date(2026, 6, 23), date(2026, 7, 13), date(2026, 6, 22),
                    date(2026, 7, 14)):
            assert len(seen.colours_in(box(day))) == 1, day  # one plain colour


@pytest.mark.parametrize("language", ["en", "pl"])
@pytest.mark.parametrize("width", [WIDE, NARROW])
@pytest.mark.parametrize("dark", [False, True])
def test_what_the_calendar_draws_is_seen_on_the_card(width, dark, language):
    """Against the card it is on: the names of the months as text, each of them as a mark at
    least; the hatching of each day not known as a mark, its lines (a pixel wide, at an angle,
    so never in their full strength) not much weaker; a day without an activity faintly, yet
    seen."""
    year = a_year(gap=(date(2026, 6, 23), date(2026, 7, 13)))
    with in_language(language), drawn(year, width, dark) as (_calendar, pixels):
        seen = Seen(pixels, CARD[dark])
        places = seen.places()

        def strongest(left, top, right, bottom) -> float:
            return max(contrast(hex_of(pixels[y][x]), CARD[dark])
                       for y in range(top, bottom) for x in range(left, right))

        def box(day):
            (place,) = expected([day], halves=width == NARROW)
            return places[place]
        names = [strongest(left, rows[0] - 14, right, rows[0])
                 for rows, spans in zip(seen.strips, seen.names(), strict=True)
                 for left, right in spans]
        assert len(names) == 12 and max(names) >= 4.5 and min(names) >= NON_TEXT_CONTRAST
        for day in every_day(date(2026, 6, 24), date(2026, 7, 12)):
            left, top, right, bottom = box(day)
            assert strongest(left, top, right, bottom) >= NON_TEXT_CONTRAST, day
            assert strongest(left + 2, top + 2, right - 2, bottom - 2) >= 2.5, day
        assert contrast(hex_of(seen.middle(box(date(2026, 5, 6)))), CARD[dark]) >= 1.15


def test_the_legend_s_hatched_cell_is_the_calendar_s():
    """With days not known the legend has one cell more, hatched as they are."""
    with legend_drawn(False) as legend:
        plain = len(swatches(legend, False))
    with legend_drawn(False, unknown=True) as legend:
        from gi.repository import Gtk

        areas = [w for w in descendants(legend) if isinstance(w, Gtk.DrawingArea)]
        pixels = colours_of(areas[0], CARD[False])
        (box,) = blobs(pixels, CARD[False])
        inside = {pixels[y][x] for y in range(box[1] + 2, box[3] - 2)
                  for x in range(box[0] + 2, box[2] - 2)}
        assert (255, 255, 255) in inside and len(inside) > 1
        assert len(areas) == 2
        assert len(swatches(legend, False)) == plain + 1


# --- its size ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("width", [214, 240, NARROW, 360, 420, 500, 527, 528, WIDE, 600])
def test_everything_is_drawn_whole_whatever_the_width(width):
    """Within its width and height, nothing at its edges cut: one strip where a whole year
    fits, two half-years where it does not, never a cell too small to see nor two touching."""
    with drawn(a_year((date(2026, 12, 31), 3600.0), today=date(2026, 12, 31)),
               width) as (calendar, pixels):
        assert calendar.get_width() == width
        seen = Seen(pixels, CARD[False])
        places = seen.places()
        assert len(seen.cells) == 365
        assert max(r for _x, _y, r, _b in seen.cells) <= width
        assert max(b for *_rest, b in seen.cells) <= calendar.get_height()
        assert all(r <= width and b <= calendar.get_height() for _x, _y, r, b in seen.text)
        assert 6 <= seen.size < seen.pitch
        halves = len(seen.strips) == 2
        assert set(places) == expected(every_day(date(2026, 1, 1), date(2026, 12, 31)), halves)
        assert halves is (width < 528)  # 53 weeks of 10 px, the last without its gap


def test_a_leap_year_from_a_sunday_takes_two_half_years_in_a_wide_window():
    """54 weeks: a pixel more than the card of a wide window has room for."""
    year = a_year(oldest=date(2039, 1, 1), today=date(2040, 12, 31))
    with drawn(year) as (_calendar, pixels):
        seen = Seen(pixels, CARD[False])
        assert len(seen.strips) == 2 and len(seen.cells) == 366
        assert max(r for _x, _y, r, _b in seen.cells) <= WIDE


def test_its_height_follows_from_its_width_and_the_narrowest_fits_the_window():
    from gi.repository import Gtk

    from openexpress.gui.activities_calendar import Calendar

    calendar = Calendar(a_year())
    assert calendar.get_request_mode() == Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH
    least, natural = calendar.measure(Gtk.Orientation.HORIZONTAL, -1)[:2]
    assert least <= NARROW <= natural <= WIDE
    tall = [calendar.measure(Gtk.Orientation.VERTICAL, w)[1] for w in (NARROW, WIDE)]
    assert tall[0] > tall[1] > 0  # two half-years are taller than a strip


def test_drawn_again_it_is_the_same():
    year = a_year(*TIMES, gap=(date(2026, 6, 23), date(2026, 7, 13)))
    with drawn(year) as (calendar, first):
        calendar.queue_draw()
        iterate(0.1)
        assert colours_of(calendar, CARD[False]) == first
    with drawn(year) as (_calendar, second):
        assert second == first


# --- the months ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("language", ["en", "pl"])
@pytest.mark.parametrize("width", [214, NARROW, 420, WIDE, 600])
def test_the_names_of_the_months_stand_over_their_weeks_and_never_touch(language, width):
    """Each of the twelve above the column of the first whole week of its month (January and
    July in two half-years above their first), whole and apart from the next one."""
    with in_language(language), drawn(a_year(today=date(2026, 12, 31)),
                                      width) as (calendar, pixels):
        seen = Seen(pixels, CARD[False])
        names = seen.names()
        assert [len(strip) for strip in names] == ([6, 6] if len(names) == 2 else [12])
        for n, strip in enumerate(names):
            begin = date(2026, 6 * n + 1, 1)
            for (left, right), month in zip(strip, range(6 * n + 1, 13), strict=False):
                first = date(2026, month, 1)
                column = week(first, begin)
                if first.weekday() and first != begin:
                    column += 1  # the first week whole in the month
                assert -2 <= left - column * seen.pitch <= 3, (month, left)
                assert right <= calendar.get_width()
            assert all(b[0] - a[1] >= 4 for a, b in itertools.pairwise(strip))


@pytest.mark.parametrize("language", ["en", "pl"])
def test_the_names_are_the_language_s(language):
    from openexpress.gui import words

    with in_language(language):
        assert [words.month_name(m) for m in range(1, 13)] == NAMES[language]


def test_the_names_drawn_follow_the_window_s_language_and_not_the_system_s():
    """The same picture whatever the locale of the system; another in another language."""
    import locale

    def above(language: str, system: str):
        before = locale.setlocale(locale.LC_TIME)
        locale.setlocale(locale.LC_TIME, system)
        try:
            with in_language(language), drawn(a_year()) as (_calendar, pixels):
                return pixels[:Seen(pixels, CARD[False]).strips[0][0]]
        finally:
            locale.setlocale(locale.LC_TIME, before)

    systems = ["C.UTF-8"]
    with contextlib.suppress(locale.Error):
        before = locale.setlocale(locale.LC_TIME)
        locale.setlocale(locale.LC_TIME, "pl_PL.UTF-8")
        locale.setlocale(locale.LC_TIME, before)
        systems.append("pl_PL.UTF-8")
    english = [above("en", system) for system in systems]
    polish = [above("pl", system) for system in systems]
    assert all(found == english[0] for found in english)
    assert all(found == polish[0] for found in polish)
    assert english[0] != polish[0]


@pytest.mark.parametrize("width", [NARROW, WIDE])
def test_long_names_are_drawn_whole_or_not_at_all(monkeypatch, width):
    """A translation longer than its month: none cut at the edge and none into the next one,
    those without room left out."""
    from openexpress.gui import words

    monkeypatch.setattr(words, "month_name", lambda month: "Wwwwwww")
    with drawn(a_year(today=date(2026, 12, 31)), width) as (calendar, pixels):
        names = Seen(pixels, CARD[False]).names()
        wide = {right - left for strip in names for left, right in strip}
        assert len(wide) == 1 and wide.pop() > 40  # each the same word, whole
        assert all(2 <= len(strip) <= 6 * (3 - len(names)) for strip in names)
        assert all(b[0] - a[1] >= 4 for strip in names for a, b in itertools.pairwise(strip))
        assert max(right for strip in names for _left, right in strip) <= calendar.get_width()


def test_a_name_as_wide_as_its_month_is_whole_also_in_december(monkeypatch):
    """The calendar no wider than its strip, where December has 38 px to its end: a name of 39
    to 41 px, which every other month has room for, is whole there too."""
    from openexpress.gui import words

    with drawn(a_year(), 528) as (calendar, _pixels):
        name = next(n for n in ("i" * k for k in range(5, 30))
                    if calendar.create_pango_layout(n).get_pixel_size()[0] >= 39)
        assert calendar.create_pango_layout(name).get_pixel_size()[0] <= 41
    monkeypatch.setattr(words, "month_name", lambda month: name)
    with drawn(a_year(today=date(2026, 12, 31)), 528) as (calendar, pixels):
        assert calendar.get_width() == 528
        (names,) = Seen(pixels, CARD[False]).names()
        assert len({right - left for left, right in names}) == 1  # each whole
        assert names[-1][1] > 500  # December is there


# --- for a screen reader, and the words -----------------------------------------------------------------

@pytest.mark.parametrize("language", ["en", "pl"])
def test_the_calendar_is_a_picture_named_for_a_screen_reader(monkeypatch, language):
    """GTK gives no way to read an accessible property back, so the call that sets it is
    watched."""
    from gi.repository import Gtk

    from openexpress.gui.activities_calendar import Calendar

    told = []
    real = Calendar.update_property

    def update(widget, properties, values):
        told.append(dict(zip(properties, values, strict=True)))
        return real(widget, properties, values)

    monkeypatch.setattr(Calendar, "update_property", update)
    with in_language(language):
        calendar = Calendar(a_year())
    name = {"en": "Activities by day", "pl": "Aktywności według dni"}[language]
    assert told == [{Gtk.AccessibleProperty.LABEL: name}]
    assert calendar.get_accessible_role() == Gtk.AccessibleRole.IMG


@pytest.mark.parametrize("language", ["en", "pl"])
@pytest.mark.parametrize("unknown", [False, True])
def test_the_words_of_the_legend(language, unknown):
    from gi.repository import Gtk

    from openexpress.gui import activities_calendar

    with in_language(language):
        legend = activities_calendar.legend(unknown)
    said = [w.get_text() for w in descendants(legend) if isinstance(w, Gtk.Label)]
    words_ = {"en": ["Not known", "Less", "More"], "pl": ["Nieznane", "Mniej", "Więcej"]}[language]
    assert said == (words_ if unknown else words_[1:])


@pytest.mark.parametrize("language", ["en", "pl"])
def test_the_sentence_of_a_gap(language):
    """One sentence of it, with its days in digits, without a full stop."""
    from openexpress.gui import words

    with in_language(language):
        said = words.gap_days_text(activity_year.Gap(date(2026, 6, 24), date(2026, 7, 12)))
    assert said.replace("\u00a0", " ") == {
        "en": ("The device may have deleted activities from 2026-06-24 to 2026-07-12 before "
               "openExpress could record them"),
        "pl": ("Urządzenie mogło usunąć aktywności z okresu od 24.06.2026 do 12.07.2026, zanim "
               "openExpress zdążył je zapisać")}[language]


@pytest.mark.parametrize("language", ["en", "pl"])
@pytest.mark.parametrize("width", [WIDE, NARROW])
def test_each_gap_has_its_sentence_under_the_calendar(language, width):
    """Two in the year: both sentences, whole, in the order of their days, under the legend."""
    from gi.repository import Gtk

    from openexpress.gui import words

    year = a_year(gaps=((date(2026, 2, 9), date(2026, 2, 20)),
                        (date(2026, 9, 10), date(2026, 10, 1))))
    with in_language(language), card_drawn(year, width) as (card, _calendar, _seen):
        days = [(date(2026, 2, 10), date(2026, 2, 19)), (date(2026, 9, 11), date(2026, 9, 30))]
        shown = [w for w in descendants(card) if isinstance(w, Gtk.Label) and w.get_mapped()
                 and any(words.tile_day(day) in w.get_text() for pair in days for day in pair)]
        assert [[words.tile_day(day) in w.get_text() for pair in days for day in pair]
                for w in shown] == [[True, True, False, False], [False, False, True, True]]
        boxes = [w.compute_bounds(card)[1] for w in shown]
        assert boxes[0].get_y() + boxes[0].get_height() <= boxes[1].get_y()
        for w, box in zip(shown, boxes, strict=True):
            layout = w.get_layout()
            assert not layout.is_ellipsized()
            assert layout.get_pixel_size()[0] <= w.get_width()
            assert layout.get_pixel_size()[1] <= w.get_height()
            assert box.get_x() + box.get_width() <= card.get_width()
        (more,) = [w for w in descendants(card) if isinstance(w, Gtk.Label)
                   and w.get_text() in ("More", "Więcej")]
        legend = more.compute_bounds(card)[1]
        assert legend.get_y() + legend.get_height() <= boxes[0].get_y()


# --- the reading of a day ---------------------------------------------------------------------------

READ_DAYS = [(date(2026, 8, 10), 4 * 3600 + 16 * 60), (date(2026, 6, 14), 1200.0),
             (date(2026, 6, 14), 3000.0), (date(2026, 11, 26), 45 * 60)]
READING = {
    "en": {"one": "2026-08-10: 1 activity, 4:16", "two": "2026-06-14: 2 activities, 1:10",
           "none": "2026-05-06: no activities", "unknown": "2026-07-01: not known"},
    "pl": {"one": "10.08.2026: 1 aktywność, 4:16", "two": "14.06.2026: 2 aktywności, 1:10",
           "none": "06.05.2026: bez aktywności", "unknown": "01.07.2026: nieznane"}}
ASKED = {"one": date(2026, 8, 10), "two": date(2026, 6, 14), "none": date(2026, 5, 6),
         "unknown": date(2026, 7, 1)}


def read_year():
    return a_year(*READ_DAYS, gap=(date(2026, 6, 23), date(2026, 7, 13)))


@contextlib.contextmanager
def card_drawn(year, width: int = WIDE, dark: bool = False):
    """The card of the calendar in a presented window, as wide as the page's column is: the
    card, its calendar and what the calendar's pixels show."""
    from gi.repository import Adw, Gtk

    from openexpress.gui import activities_calendar

    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT)
    program_style()
    card = activities_calendar.card(year)
    holder = Adw.Clamp(child=card, maximum_size=width + 24, tightening_threshold=width + 24,
                       valign=Gtk.Align.START)
    toplevel = in_a_window(holder, width + 64)
    (calendar,) = [w for w in descendants(card)
                   if isinstance(w, activities_calendar.Calendar)]
    assert calendar.get_width() == width
    try:
        yield card, calendar, Seen(colours_of(calendar, CARD[dark]), CARD[dark])
    finally:
        toplevel.destroy()
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)


def said_in(card) -> list[str]:
    """What the labels of the card show now, top to bottom, hard spaces as plain ones."""
    from gi.repository import Gtk

    return [w.get_text().replace("\u00a0", " ") for w in descendants(card)
            if isinstance(w, Gtk.Label) and w.get_mapped() and w.get_text()]


def reading(card) -> str | None:
    """The sentence of a day the card shows, the only one with a colon; None without one."""
    found = [text for text in said_in(card) if ": " in text]
    assert len(found) <= 1
    return found[0] if found else None


def controller(widget, kind: str):
    from gi.repository import Gtk

    types_ = {"motion": Gtk.EventControllerMotion, "click": Gtk.GestureClick,
              "keys": Gtk.EventControllerKey, "focus": Gtk.EventControllerFocus}
    model = widget.observe_controllers()
    (found,) = [c for c in (model.get_item(n) for n in range(model.get_n_items()))
                if isinstance(c, types_[kind])]
    return found


def spot(seen, day: date) -> tuple[float, float]:
    """Where the middle of a day's cell is drawn, or would be: from the cells there are."""
    halves = len(seen.strips) == 2
    ((strip, column, row),) = expected([day], halves)
    return (column * seen.pitch + seen.size / 2,
            seen.strips[strip][0] + row * seen.pitch + seen.size / 2)


def point(calendar, seen, day: date) -> None:
    """The mouse moved over a day's cell."""
    controller(calendar, "motion").emit("motion", *spot(seen, day))
    iterate(0.02)


def press(calendar, seen, day: date) -> None:
    """A day's cell clicked, or tapped."""
    controller(calendar, "click").emit("pressed", 1, *spot(seen, day))
    iterate(0.02)


def key(calendar, name: str) -> bool:
    from gi.repository import Gdk

    handled = controller(calendar, "keys").emit(
        "key-pressed", getattr(Gdk, f"KEY_{name}"), 0, Gdk.ModifierType(0))
    iterate(0.02)
    return handled


def marked(calendar, seen, before) -> date | None:
    """The day whose cell the ring stands around: what changed of the pixels is centred on it;
    None when nothing changed."""
    after = colours_of(calendar, seen.background)
    changed = [(x, y) for y, row in enumerate(after) for x, pixel in enumerate(row)
               if pixel != before[y][x]]
    if not changed:
        return None
    xs, ys = [x for x, _y in changed], [y for _x, y in changed]
    middle = ((min(xs) + max(xs) + 1) / 2, (min(ys) + max(ys) + 1) / 2)
    halves = len(seen.strips) == 2
    for day in every_day(date(2026, 1, 1), TODAY):
        at = spot(seen, day)
        if abs(at[0] - middle[0]) <= 1.5 and abs(at[1] - middle[1]) <= 1.5:
            assert max(xs) - min(xs) < seen.size + 8 and max(ys) - min(ys) < seen.size + 8
            assert expected([day], halves)
            return day
    raise AssertionError(f"a mark around no day: {middle}")


@pytest.mark.parametrize("language", ["en", "pl"])
@pytest.mark.parametrize("width", [WIDE, NARROW])
@pytest.mark.parametrize("asked", list(ASKED))
def test_the_day_under_the_mouse_is_read(language, width, asked):
    """Its date, how many activities and how long, none, or that it is not known; a ring around
    its cell. Nothing is read before."""
    with in_language(language), card_drawn(read_year(), width) as (card, calendar, seen):
        assert reading(card) is None
        point(calendar, seen, ASKED[asked])
        assert reading(card) == READING[language][asked]
        assert marked(calendar, seen, seen.pixels) == ASKED[asked]


def changed(before, after) -> tuple[tuple, list[float]]:
    """The box (left, top, right, bottom) of the pixels that changed, and how each contrasts
    with what it was."""
    places = [(x, y) for y, row in enumerate(after) for x, pixel in enumerate(row)
              if pixel != before[y][x]]
    xs, ys = [x for x, _y in places], [y for _x, y in places]
    return ((min(xs), min(ys), max(xs) + 1, max(ys) + 1),
            [contrast(hex_of(after[y][x]), hex_of(before[y][x])) for x, y in places])


def of_the_card(card, calendar, dark: bool, under: str | None = None) -> list:
    """The pixels of the card down to a little under the calendar, above what is under it
    (`under`, its colour as seen when not given)."""
    end = calendar.compute_bounds(card)[1]
    return colours_of(card, under or CARD[dark])[:int(end.get_y() + end.get_height()) + 8]


@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize("width", [WIDE, NARROW])
@pytest.mark.parametrize("day", [date(2026, 6, 10), date(2026, 1, 4), date(2026, 6, 28),
                                 date(2026, 3, 2)])
def test_the_ring_of_the_day_read_is_seen_and_whole(width, dark, day):
    """On every side of the cell alike, also in the first column, on a Sunday at the bottom and
    on a Monday under the months; as a mark against what it is drawn on."""
    with card_drawn(read_year(), width, dark) as (card, calendar, seen):
        before = of_the_card(card, calendar, dark)
        press(calendar, seen, day)
        iterate(0.1)
        box, contrasts = changed(before, of_the_card(card, calendar, dark))
        cells = calendar.compute_bounds(card)[1]
        x, y = spot(seen, day)
        left, top = cells.get_x() + x - seen.size / 2, cells.get_y() + y - seen.size / 2
        out = [left - box[0], top - box[1], box[2] - left - seen.size, box[3] - top - seen.size]
        assert len(set(out)) == 1 and out[0] >= 2, out
        assert max(contrasts) >= NON_TEXT_CONTRAST
        assert len(contrasts) >= 4 * seen.size  # around the cell, not a part of it


@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize("width", [WIDE, NARROW])
def test_the_focus_from_the_keyboard_is_seen_around_the_calendar(width, dark):
    """A frame on all four sides, outside the cells and within the card; none of the focus of
    a click, and none once the focus is elsewhere."""
    from gi.repository import Gtk

    with card_drawn(read_year(), width, dark) as (card, calendar, seen):
        toplevel = card.get_root()
        (button,) = [w for w in descendants(toplevel) if isinstance(w, Gtk.Button)]
        press(calendar, seen, ASKED["one"])  # what is read stays the same from here on
        clicked = of_the_card(card, calendar, dark)
        button.grab_focus()
        iterate(0.1)
        without = of_the_card(card, calendar, dark)
        assert clicked == without
        toplevel.set_focus_visible(True)
        assert calendar.grab_focus()
        toplevel.set_focus_visible(True)
        iterate(0.1)
        framed = of_the_card(card, calendar, dark)
        (left, top, right, bottom), contrasts = changed(without, framed)
        cells = calendar.compute_bounds(card)[1]
        ends = (cells.get_x(), cells.get_y(), cells.get_x() + cells.get_width(),
                cells.get_y() + cells.get_height())
        assert 0 <= left < ends[0] and 0 <= top < ends[1]
        assert ends[2] < right <= card.get_width() and ends[3] < bottom <= len(framed)
        middle = ((left + right) // 2, (top + bottom) // 2)

        def unlike(x: int, y: int) -> bool:
            return framed[y][x] != without[y][x]
        for x in range(left, right):
            assert unlike(x, top) and unlike(x, bottom - 1), x
        for y in range(top, bottom):
            assert unlike(left, y) and unlike(right - 1, y), y
        assert not unlike(middle[0], middle[1])  # a frame, nothing over the cells
        assert max(contrasts) >= 2
        button.grab_focus()
        iterate(0.1)
        assert of_the_card(card, calendar, dark) == without


@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize("accent", ACCENTS)
def test_the_frame_of_the_focus_stands_out_in_each_accent_colour(in_the_window, accent, dark):
    """On the card, as drawn, on all four sides, for every accent colour of the desktop and the
    blue of a libadwaita that has none."""
    from gi.repository import Gtk

    colour = accent_drawn(accent, dark)
    in_the_window("accent_colour", lambda: colour)
    with card_drawn(read_year(), WIDE, dark) as (card, calendar, seen):
        press(calendar, seen, ASKED["one"])
        toplevel = card.get_root()
        (button,) = [w for w in descendants(toplevel) if isinstance(w, Gtk.Button)]
        button.grab_focus()
        iterate(0.1)
        without = of_the_card(card, calendar, dark, PAGE[dark])
        toplevel.set_focus_visible(True)
        assert calendar.grab_focus()
        toplevel.set_focus_visible(True)
        iterate(0.1)
        framed = of_the_card(card, calendar, dark, PAGE[dark])
        (left, top, right, bottom), _found = changed(without, framed)
        edges = [(x, y) for x in range(left, right) for y in (top, top + 1, bottom - 2, bottom - 1)]
        edges += [(x, y) for y in range(top, bottom) for x in (left, left + 1, right - 2, right - 1)]
        found = [contrast(hex_of(framed[y][x]), hex_of(without[y][x])) for x, y in edges]
        assert min(found) >= NON_TEXT_CONTRAST, (accent, round(min(found), 2))


@pytest.mark.parametrize("asked", list(ASKED))
def test_a_click_or_a_tap_reads_the_day_and_opens_nothing(asked):
    """And the keys go on from there: the calendar has the focus."""
    with card_drawn(read_year()) as (card, calendar, seen):
        press(calendar, seen, ASKED[asked])
        assert reading(card) == READING["en"][asked]
        assert calendar.has_focus()
        assert key(calendar, "Down")
        assert reading(card).startswith(f"{ASKED[asked] + timedelta(1)}:")


@pytest.mark.parametrize("width", [WIDE, NARROW])
def test_a_day_without_a_cell_is_never_read(width):
    """After today, before the range, the names of the months and the room between the
    half-years: the reading stays as it was, and there is none at first."""
    year = a_year((date(2026, 5, 4), 3600.0), oldest=date(2026, 3, 2))
    with card_drawn(year, width) as (card, calendar, seen):
        for day in (TODAY + timedelta(1), date(2026, 12, 25), date(2026, 12, 31)):
            x, y = spot(seen, day)
            for which, args in (("motion", (x, y)), ("click", (1, x, y))):
                controller(calendar, which).emit(
                    {"motion": "motion", "click": "pressed"}[which], *args)
                iterate(0.02)
            assert reading(card) is None, day
        assert marked(calendar, seen, seen.pixels) is None
        point(calendar, seen, date(2026, 5, 4))
        before = reading(card)
        assert before == "2026-05-04: 1 activity, 1:00"
        places = [(2, 2), (seen.pitch, seen.strips[0][0] - 6), (calendar.get_width() - 1, 3)]
        if width == NARROW:  # the room under the first half-year's Sundays, week by week
            places += [(column * seen.pitch + 3, seen.strips[0][0] + 7 * seen.pitch + 3)
                       for column in range(10, 26)]
        for x, y in places:
            controller(calendar, "motion").emit("motion", float(x), float(y))
            iterate(0.02)
            assert reading(card) == before, (x, y)
        for day in (date(2026, 1, 5), date(2026, 3, 1), TODAY + timedelta(2)):
            point(calendar, seen, day)
            assert reading(card) == before, day


# --- the keys ---------------------------------------------------------------------------------------

def test_the_keys_go_by_a_day_down_the_column_and_by_a_week_across():
    with card_drawn(read_year()) as (card, calendar, seen):
        press(calendar, seen, date(2026, 8, 10))  # a Monday
        for name, day in (("Down", date(2026, 8, 11)), ("Down", date(2026, 8, 12)),
                          ("Up", date(2026, 8, 11)), ("Right", date(2026, 8, 18)),
                          ("Right", date(2026, 8, 25)), ("Left", date(2026, 8, 18)),
                          ("KP_Left", date(2026, 8, 11)), ("KP_Up", date(2026, 8, 10)),
                          ("Up", date(2026, 8, 9)),  # over the Monday: the Sunday before
                          ("Down", date(2026, 8, 10)), ("Home", date(2026, 1, 1)),
                          ("End", TODAY)):
            assert key(calendar, name), name
            assert reading(card).startswith(f"{day}:"), (name, reading(card))
            assert marked(calendar, seen, seen.pixels) == day, name


def test_the_keys_stop_at_the_ends_of_what_is_known():
    """Never before the range, after today nor past the year; the ring and the reading stay,
    and the key is taken all the same (the focus does not leave with an arrow)."""
    first = date(2026, 3, 4)  # a Wednesday
    with card_drawn(a_year(oldest=first)) as (card, calendar, seen):
        press(calendar, seen, first)
        for name in ("Up", "Left"):
            assert key(calendar, name)
            assert reading(card).startswith(f"{first}:"), name
        assert key(calendar, "End")
        assert reading(card).startswith(f"{TODAY}:")
        for name in ("Down", "Right"):
            assert key(calendar, name)
            assert reading(card).startswith(f"{TODAY}:"), name
        assert key(calendar, "Home")
        assert reading(card).startswith(f"{first}:")


def test_tab_and_any_other_key_are_not_the_calendar_s():
    with card_drawn(read_year()) as (card, calendar, _seen):
        for name in ("Tab", "Escape", "a", "Return", "space", "Page_Down"):
            assert not key(calendar, name), name
        assert reading(card) is None


@pytest.mark.parametrize("held", ["ALT_MASK", "CONTROL_MASK", "SUPER_MASK", "META_MASK"])
def test_a_key_held_with_alt_control_or_super_is_the_window_s(held):
    """Alt and an arrow go back in the window's pages, Control and Home to the page's top: the
    calendar takes none of them, and reads no other day. Shift alone leaves its keys to it."""
    from gi.repository import Gdk

    with card_drawn(read_year()) as (card, calendar, seen):
        press(calendar, seen, ASKED["one"])
        keys = controller(calendar, "keys")
        for name in ("Left", "Right", "Up", "Down", "Home", "End", "KP_Left", "KP_Home"):
            assert not keys.emit("key-pressed", getattr(Gdk, f"KEY_{name}"), 0,
                                 getattr(Gdk.ModifierType, held)), name
            iterate(0.02)
            assert reading(card) == READING["en"]["one"], name
        assert keys.emit("key-pressed", Gdk.KEY_Down, 0, Gdk.ModifierType.SHIFT_MASK)
        # Caps Lock and Num Lock are no keys held.
        assert keys.emit("key-pressed", Gdk.KEY_Up, 0, Gdk.ModifierType.LOCK_MASK)


def test_the_focus_from_the_keyboard_reads_the_last_day():
    """Reached with Tab: the calendar takes the focus, and says what there is to say of today;
    once a day is chosen, coming back says that one."""
    with card_drawn(read_year()) as (card, calendar, seen):
        assert calendar.get_focusable()
        assert calendar.grab_focus()
        iterate(0.1)
        assert reading(card) == "2026-11-26: 1 activity, 0:45"
        assert marked(calendar, seen, seen.pixels) == TODAY
        key(calendar, "Up")
        controller(calendar, "focus").emit("leave")
        controller(calendar, "focus").emit("enter")
        iterate(0.02)
        assert reading(card) == "2026-11-25: no activities"


# --- the same for a screen reader ---------------------------------------------------------------------

@pytest.mark.parametrize("language", ["en", "pl"])
def test_a_screen_reader_gets_the_sentence_the_window_shows(monkeypatch, language):
    """The calendar's description is the sentence under it, whichever way the day came: the
    mouse, a tap, a key."""
    from gi.repository import Gtk

    from openexpress.gui.activities_calendar import Calendar

    told = []
    real = Calendar.update_property

    def update(widget, properties, values):
        told.append(dict(zip(properties, values, strict=True)))
        return real(widget, properties, values)

    monkeypatch.setattr(Calendar, "update_property", update)
    with in_language(language), card_drawn(read_year()) as (card, calendar, seen):
        del told[:]
        shown = []
        for how, day in ((point, ASKED["one"]), (press, ASKED["unknown"]),
                         (point, ASKED["two"]), (press, ASKED["none"])):
            how(calendar, seen, day)
            shown.append(reading(card))
        key(calendar, "Down")
        shown.append(reading(card))
        heard = [t[Gtk.AccessibleProperty.DESCRIPTION].replace("\u00a0", " ") for t in told
                 if Gtk.AccessibleProperty.DESCRIPTION in t]
        assert heard == shown
        assert shown[:4] == [READING[language][k] for k in ("one", "unknown", "two", "none")]


# --- its room -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("language", ["en", "pl"])
@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize("width", [WIDE, NARROW])
def test_the_reading_has_room_without_widening_the_card(language, dark, width):
    """Beside the legend in a wide card, above it in a narrow one; whole; the card no wider
    with a reading than without, and not narrower than it needs."""
    from gi.repository import Gtk

    with in_language(language), card_drawn(read_year(), width, dark) as (card, calendar, seen):
        least = card.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
        tall = calendar.get_height()
        for asked, day in ASKED.items():
            press(calendar, seen, day)
            iterate(0.1)
            assert card.measure(Gtk.Orientation.HORIZONTAL, -1)[0] == least <= NARROW + 24
            assert card.get_width() == width + 24 and calendar.get_height() == tall
            (said,) = [w for w in descendants(card) if isinstance(w, Gtk.Label)
                       and w.get_text().replace("\u00a0", " ") == READING[language][asked]]
            layout = said.get_layout()
            assert not layout.is_ellipsized()
            assert layout.get_pixel_size()[0] <= said.get_width()
            (less,) = [w for w in descendants(card) if isinstance(w, Gtk.Label)
                       and w.get_text() in ("Less", "Mniej")]
            (more,) = [w for w in descendants(card) if isinstance(w, Gtk.Label)
                       and w.get_text() in ("More", "Więcej")]
            cells, left, right = (w.compute_bounds(card)[1] for w in (calendar, said, more))
            assert left.get_x() == cells.get_x()  # in line with the calendar, at both its ends
            assert (right.get_x() + right.get_width()
                    == cells.get_x() + cells.get_width())
            boxes = [w.compute_bounds(card)[1] for w in (said, less)]
            middles = [b.get_y() + b.get_height() / 2 for b in boxes]
            if width == WIDE:
                assert abs(middles[0] - middles[1]) <= 3  # on one line
                assert boxes[0].get_x() + boxes[0].get_width() <= boxes[1].get_x()
            else:
                assert boxes[0].get_y() + boxes[0].get_height() <= boxes[1].get_y()


@pytest.mark.parametrize("language", ["en", "pl"])
@pytest.mark.parametrize("width", [WIDE, NARROW])
@pytest.mark.parametrize("gap", [None, (date(2026, 6, 23), date(2026, 7, 13))])
def test_the_legend_ends_with_the_calendar_before_a_day_is_read_and_after(language, width, gap):
    """On the card's one side, in line with the calendar's end, from the start."""
    from gi.repository import Gtk

    with in_language(language), card_drawn(a_year(*READ_DAYS, gap=gap),
                                           width) as (card, calendar, seen):
        def ends() -> tuple[float, float]:
            (more,) = [w for w in descendants(card) if isinstance(w, Gtk.Label)
                       and w.get_text() in ("More", "Więcej")]
            boxes = [w.compute_bounds(card)[1] for w in (more, calendar)]
            return tuple(b.get_x() + b.get_width() for b in boxes)
        assert ends()[0] == ends()[1]
        if gap is None:  # no room kept for a reading: the legend right above the card's margin
            (less,) = [w for w in descendants(card) if isinstance(w, Gtk.Label)
                       and w.get_text() in ("Less", "Mniej")]
            box = less.get_parent().compute_bounds(card)[1]
            assert box.get_y() + box.get_height() == card.get_height() - 12
            cells = calendar.compute_bounds(card)[1]
            assert box.get_y() == cells.get_y() + cells.get_height() + 12
        press(calendar, seen, ASKED["one"])
        iterate(0.1)
        assert ends()[0] == ends()[1]


@pytest.mark.parametrize("width", [WIDE, NARROW])
@pytest.mark.parametrize("letters", [30, 60, 200])
def test_a_long_sentence_of_a_day_wraps_above_the_legend(monkeypatch, width, letters):
    """A long translation: on the legend's line while it fits, else above it; whole, never over
    the legend nor past the card."""
    from gi.repository import Gtk

    from openexpress.gui import words

    sentence = "2026-08-10: " + " ".join(["made"] * (letters // 5))
    monkeypatch.setattr(words, "day_text", lambda year, day: sentence)
    with card_drawn(read_year(), width) as (card, calendar, seen):
        press(calendar, seen, ASKED["one"])
        iterate(0.1)
        (said,) = [w for w in descendants(card) if isinstance(w, Gtk.Label)
                   and w.get_text() == sentence]
        (less,) = [w for w in descendants(card) if isinstance(w, Gtk.Label)
                   and w.get_text() == "Less"]
        legend = less.get_parent().compute_bounds(card)[1]
        box = said.compute_bounds(card)[1]
        assert box.get_x() + box.get_width() <= card.get_width() - 12
        layout = said.get_layout()
        assert not layout.is_ellipsized() and layout.get_pixel_size()[1] <= said.get_height()
        beside = box.get_y() + box.get_height() > legend.get_y()
        assert beside is (width == WIDE and letters == 30)
        if beside:
            assert box.get_x() + box.get_width() <= legend.get_x()
        else:
            assert box.get_y() + box.get_height() <= legend.get_y()


@pytest.mark.parametrize("language", ["en", "pl"])
@pytest.mark.parametrize("width", [WIDE, NARROW])
def test_the_card_stays_as_tall_from_one_day_to_the_next(language, width):
    """Once a day is read, another one moves nothing under the calendar: a short sentence that
    would fit beside the legend in a narrow card stands above it all the same."""
    year = a_year(*READ_DAYS, *[(date(2026, 4, 1), 3000.0)] * 24)
    with in_language(language), card_drawn(year, width) as (card, calendar, seen):
        tall = set()
        for day in (date(2026, 4, 1), ASKED["none"], ASKED["one"], ASKED["unknown"]):
            press(calendar, seen, day)
            iterate(0.1)
            tall.add(card.get_height())
        assert len(tall) == 1


# --- nothing left behind ---------------------------------------------------------------------------

def test_a_card_drawn_anew_reads_nothing_and_the_old_one_is_gone():
    """The page drawn again, or the device unplugged: the new card has no reading, and the old
    one's widgets do not stay."""
    import gc

    gone = []
    with card_drawn(read_year()) as (card, calendar, seen):
        press(calendar, seen, ASKED["one"])
        key(calendar, "Left")
        assert reading(card) is not None
        calendar.weak_ref(lambda: gone.append("calendar"))
        card.weak_ref(lambda: gone.append("card"))
        del calendar, card, seen
    for _time in range(5):
        iterate(0.05)
        gc.collect()
    assert sorted(gone) == ["calendar", "card"]
    with card_drawn(read_year()) as (card, _calendar, _seen):
        assert reading(card) is None


@pytest.mark.parametrize("language", ["en", "pl"])
def test_the_words_of_a_day(language):
    from openexpress.gui import words

    year = read_year()
    with in_language(language):
        said = {k: words.day_text(year, day).replace("\u00a0", " ") for k, day in ASKED.items()}
        assert said == READING[language]
        five = a_year(*[(date(2026, 4, 1), 600.0)] * 5)
        assert words.day_text(five, date(2026, 4, 1)).replace("\u00a0", " ") == {
            "en": "2026-04-01: 5 activities, 0:50", "pl": "01.04.2026: 5 aktywności, 0:50"}[
                language]
