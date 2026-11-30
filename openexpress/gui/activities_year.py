"""The year on the Activities page, under what is new (gui/activities_since.py): its heading
(how many activities in this year, or since the day the journal knows the device from), its
numbers in a card (distance, time, ascent and the longest streak), its calendar in another
(gui/activities_calendar.py) and its records (the longest run, the longest ride, the most ascent
in a day), each a row that opens the page of its activity, marked when it is new; from the
device's activity journal alone (activity_year.py). Nothing for a year of which the journal
knows nothing. The words are in gui/words.py; units are the device's.
Has: nothing of the window."""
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
    """The year of today on this computer's calendar in the section `sec`, from the device's
    journal as the page read it; `view`: what is new of it, in which units (since_last.Since);
    `found`: the page's listing of the device's files, None when it is not listed."""
    today = datetime.now().date()
    year = activity_year.of_journal(journal, today.year, today)
    if year is None:
        return
    _heading(sec, year)
    if year.days:
        _numbers(sec, year, view.units)
    sec.group().add(activities_calendar.card(year))
    _records(win, sec, year, view, found)
    log.info("activities page: the year: %d activities on %d days, a streak of %d, "
             "%d days not known", year.totals.count, len(year.days), year.streak,
             len(year.unknown))


def _heading(sec, year) -> None:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=6)
    heading = Gtk.Label(label=words.year_heading(year), wrap=True, xalign=0)
    heading.add_css_class("title-2")
    box.append(heading)
    if year.since is not None:
        known = Gtk.Label(label=words.year_known_from(year.since), wrap=True, xalign=0)
        known.add_css_class("dim-label")
        box.append(known)
    sec.group().add(box)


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
