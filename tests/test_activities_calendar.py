"""The calendar of the year on the Activities page (gui/activities_calendar.py), checked on what
it draws: a cell for each day known, in the column of its week and the row of its day from
Monday down, none before the range nor after today; its shade by the day's time, as the legend
shows the shades; the hatched days; one strip or two half-years by its width alone; the names of
the months; and the legend and the sentences under it. Made-up days only."""

import contextlib
import itertools
from collections import Counter
from datetime import date, datetime, timedelta

import pytest
from fakes import (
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
WIDE, NARROW = 537, 312  # the calendar in a wide window's card and in the narrowest window's
TODAY = date(2026, 11, 26)
NAMES = {"en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov",
                "Dec"],
         "pl": ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis",
                "gru"]}


def start(day: date, hour: int = 12) -> datetime:
    return datetime(day.year, day.month, day.day, hour, 0)


def a_year(*days: tuple[date, float], oldest: date = date(2025, 3, 1), today: date = TODAY,
           gap: tuple[date, date] | None = None, year: int | None = None):
    """A made-up year as the journal gives it: the activities of `days` (a day and its seconds),
    the oldest the first connection held of `oldest`; `gap`: the day of the newest activity at
    the first connection and of the oldest at the next one."""
    lines = [journal_activity(f"{n}.fit", start(day, 6 + n % 12), timer_time=seconds)
             for n, (day, seconds) in enumerate(days)]
    lines.append(journal_activity("oldest.fit", start(oldest)))
    held = [(oldest, today)]
    if gap is not None:
        lines += [journal_activity(f"gap-{n}.fit", start(day)) for n, day in enumerate(gap)]
        held = [(oldest, gap[0]), (gap[1], today)]
    connections = [journal_connection(datetime(2026, 1, 1 + n), f"{n}",
                                      int(start(a).timestamp()), int(start(b).timestamp()))
                   for n, (a, b) in enumerate(held)]
    return activity_year.of_journal(journal_of(lines, connections), year or today.year, today)


def every_day(first: date, last: date) -> list[date]:
    return [first + timedelta(n) for n in range((last - first).days + 1)]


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
    toplevel = Gtk.Window(child=holder, default_width=width + 40, default_height=420)
    toplevel.present()
    iterate(0.2)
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
    assert said.replace(" ", " ") == {
        "en": ("The device may have deleted activities from 2026-06-24 to 2026-07-12 before "
               "openExpress could record them"),
        "pl": ("Urządzenie mogło usunąć aktywności z okresu od 24.06.2026 do 12.07.2026, zanim "
               "openExpress zdążył je zapisać")}[language]
