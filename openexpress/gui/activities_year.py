"""The year on the Activities page, under what is new (gui/activities_since.py): its heading
(how many activities in this year, or since the day the journal knows the device from), its
numbers in a card (distance, time, ascent and the longest streak), its calendar in another
(gui/activities_calendar.py) and its records (the longest run, the longest ride, the most ascent
in a day), each a row that opens the page of its activity, marked when it is new; from the
device's activity journal alone (activity_year.py). Nothing for a year of which the journal
knows nothing. Beside the heading a switch to the year before, when the journal knows an
activity of it; the year chosen stays until the device is plugged in anew. The words are in
gui/words.py; units are the device's.
Has: the year chosen when it is the one before (activities_year), and the groups of the page that
show the year (activities_year_groups)."""
from __future__ import annotations

import logging
from datetime import datetime

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402 - imports must follow gi.require_version

from openexpress import activity_year  # noqa: E402
from openexpress.gui import activities_calendar, sports, words  # noqa: E402
from openexpress.gui.activities_since import (  # noqa: E402
    SYMBOLS,
    TRIVIA_ICONS,
    number_cell,
    number_markup,
    numbers_card,
    open_page,
    read_of,
)
from openexpress.gui.window_tasks import chip  # noqa: E402
from openexpress.i18n import caption, pgettext  # noqa: E402

log = logging.getLogger(__name__)

ICON_SIZE = 24  # pixels of the icon of a record


def show(win, sec, journal, view, found) -> None:
    """The year of today on this computer's calendar in the section `sec` (or the one before,
    when it is the one chosen), from the device's journal as the page read it; `view`: what is
    new of it, in which units (since_last.Since); `found`: the page's listing of the device's
    files, None when it is not listed."""
    win.activities_year_groups = []
    today = datetime.now().date()
    years = _years(journal, today)
    if not years:
        return
    if win.activities_year not in years:
        win.activities_year = None
    year = years[win.activities_year or today.year]
    if win.activities_gap is not None:
        win.activities_gap.days = activity_year.gap_days(journal, view.gap)
    sec.group().add(YearHeading(win, year, years, view, found))
    _show_parts(win, sec, year, view, found)


def _years(journal, today) -> dict[int, activity_year.Year]:
    """The years the page has, by their number, in order: the one before today's when the
    journal knows an activity of it, then today's; none without today's."""
    year = activity_year.of_journal(journal, today.year, today)
    if year is None:
        return {}
    before = activity_year.of_journal(journal, today.year - 1, today)
    found = {before.year: before} if before is not None and before.days else {}
    return {**found, year.year: year}


def _show_parts(win, sec, year, view, found) -> None:
    """The groups under the heading of a year, at the end of the section."""
    first = len(sec.groups)
    if year.days:
        _numbers(sec, year, view.units)
    sec.group().add(activities_calendar.card(year))
    _records(win, sec, year, view, found)
    win.activities_year_groups = sec.groups[first:]
    if win.activities_gap is not None:  # said here with its days: not a second time on top
        win.activities_gap.set_visible(win.activities_gap.days not in year.gaps)
    log.info("activities page: the year: %d activities on %d days, a streak of %d, "
             "%d days not known", year.totals.count, len(year.days), year.streak,
             len(year.unknown))


def _chosen(button, win, years, view, found) -> None:
    """Another year of the switch: its parts in the place of those shown, its heading beside
    the switch; nothing else of the page is drawn again."""
    if not button.get_active() or win.session is None:
        return
    year = years[button.year]
    win.activities_year = None if button.year == max(years) else button.year
    button.get_ancestor(YearHeading).say(year)
    sec = win.sections["activities"]
    gone = win.activities_year_groups
    after = sec.groups[sec.groups.index(gone[-1]) + 1:]  # the bottom of the page
    for group in (*gone, *after):
        sec.page.remove(group)
        sec.groups.remove(group)
    _show_parts(win, sec, year, view, found)
    for group in after:
        sec.page.add(group)
        sec.groups.append(group)


class YearHeading(Gtk.Box):
    """The heading of the year shown, with the switch of the years when there are two, and
    under it from which day on the journal knows it, when not from its first."""

    __gtype_name__ = "OpenExpressYearHeading"

    def __init__(self, win, year, years, view, found):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=6)
        line = Gtk.Box(spacing=12)
        self.heading = Gtk.Label(wrap=True, xalign=0, hexpand=True)
        self.heading.add_css_class("title-2")
        line.append(self.heading)
        if len(years) > 1:
            line.append(_switch(win, year, years, view, found))
        self.append(line)
        self.known = Gtk.Label(wrap=True, xalign=0)
        self.known.add_css_class("dim-label")
        self.append(self.known)
        self.say(year)

    def say(self, year) -> None:
        self.heading.set_label(words.year_heading(year))
        self.known.set_visible(year.since is not None)
        self.known.set_label("" if year.since is None else words.year_known_from(year.since))


def _switch(win, year, years, view, found) -> Gtk.Widget:
    """A button for each of the years, the one shown pressed: a group named for a screen reader,
    which says the digits of the buttons only."""
    switch = Gtk.Box(valign=Gtk.Align.START, accessible_role=Gtk.AccessibleRole.GROUP)
    switch.update_property([Gtk.AccessibleProperty.LABEL], [words.year_switch_name()])
    switch.add_css_class("linked")
    first = None
    for number in years:
        button = Gtk.ToggleButton(label=str(number), group=first)
        button.year = number
        button.set_active(number == year.year)
        first = first or button
        button.connect("toggled", _chosen, win, years, view, found)
        switch.append(button)
    return switch


def _numbers(sec, year, units) -> None:
    """The card of the year's numbers, as that of the new activities."""
    t = year.totals
    template, number = words.year_distance(t.distance, units.miles)
    distance = number_markup(template, {"distance": number, "value": number})
    template, number = words.year_time(t.time)
    time = number_markup(template, {"hours": number})
    template, number = words.since_height(t.ascent, units.feet)
    ascent = number_markup(template, {"metres": number, "value": number})
    template, number = words.streak_text(year.streak)
    streak = number_markup(template, {"count": number})
    sec.group().add(numbers_card(
        number_cell(distance, pgettext("activity tile", "Distance")),
        number_cell(time, pgettext("activity tile", "Time")),
        number_cell(ascent, pgettext("activity tile", "Total Ascent")),
        number_cell(streak, words.streak_name())))


def _records(win, sec, year, view, found) -> None:
    """The rows of the year's records; no section without any."""
    new = {a["key"] for a in view.new}
    records = activity_year.records(year, new)
    if not records:
        return
    group = sec.group(title=GLib.markup_escape_text(words.records_heading(year.year)))
    for record in records:
        group.add(_record_row(win, record, view.units, found))


def _record_row(win, record, units, found) -> Adw.ActionRow:
    """A record: its name, the kind and the day of its activity (of several, how many), its
    value, and whether it is new. A click, or Enter, opens the page of its activity; with the
    files not listed, whether its file is there is not known and the row opens nothing."""
    title, value = words.record_title(record.kind), words.record_value(record, units)
    under = words.record_caption(record)
    row = Adw.ActionRow(title=GLib.markup_escape_text(title),
                        subtitle=GLib.markup_escape_text(under))
    group = sports.sport_group(record.activity.get("sport"))
    icon = Gtk.Image(
        icon_name=TRIVIA_ICONS["climbed"] if record.kind == "ascent" else SYMBOLS[group],
        pixel_size=ICON_SIZE, accessible_role=Gtk.AccessibleRole.PRESENTATION)
    icon.add_css_class(f"oe-sport-{group}")
    row.add_prefix(icon)
    new = words.new_record_text() if record.new else ""
    if new:
        row.add_suffix(chip(new, "accent", valign=Gtk.Align.CENTER))
    said = Gtk.Label(label=value, valign=Gtk.Align.CENTER)
    said.add_css_class("heading")
    row.add_suffix(said)
    row.update_property([Gtk.AccessibleProperty.LABEL], [caption(title, value, under, new)])
    if found is not None:
        read, activity = read_of(found, record.activity), record.activity
        row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        row.set_activatable(True)
        row.connect("activated", lambda _row: open_page(win, read, activity))
    return row
