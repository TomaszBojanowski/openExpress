"""The year on the Activities page, under what is new (gui/activities_since.py): its heading
(how many activities in this year, or since the day the journal knows the device from), its
numbers in a card (distance, time, ascent and the longest streak) and its calendar in another
(gui/activities_calendar.py), from the device's activity journal alone (activity_year.py).
Nothing for a year of which the journal knows nothing. The words are in gui/words.py; units are
the device's.
Has: nothing of the window."""
from __future__ import annotations

import logging
from datetime import datetime

import gi

gi.require_version("Gtk", "4.0")

from gi.repository import Gtk  # noqa: E402 - imports must follow gi.require_version

from openexpress import activity_year  # noqa: E402
from openexpress.gui import activities_calendar, words  # noqa: E402
from openexpress.gui.activities_since import (  # noqa: E402
    number_cell,
    number_markup,
    numbers_card,
)
from openexpress.i18n import pgettext  # noqa: E402

log = logging.getLogger(__name__)


def show(sec, journal, units) -> None:
    """The year of today on this computer's calendar in the section `sec`, from the device's
    journal as the page read it; `units`: those the page shows (since_last.Units)."""
    today = datetime.now().date()
    year = activity_year.of_journal(journal, today.year, today)
    if year is None:
        return
    _heading(sec, year)
    if year.days:
        _numbers(sec, year, units)
    sec.group().add(activities_calendar.card(year))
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
