"""The page of one activity, pushed onto the window's navigation from its row: the back arrow
and the GPX export in its header bar; on top its heading (its kind, when and on which device),
its numbers, the map of its track, its elevation and heart rate; then the chart, laps,
training effect and details; what a file that could not be read, one still being written, a
damaged one and one without a summary say; its file read again in a task from the device or
from a backup's copy. Every file is made up from the public FIT protocol."""

import contextlib
import json
import os
import re
import time
import types
from datetime import datetime
from pathlib import Path

import pytest
from fakes import (
    ACCENTS,
    FIT_EPOCH,
    FIT_HEART_RECORD,
    FIT_SESSION,
    NON_TEXT_CONTRAST,
    NON_TEXT_CONTRAST_WITH_MARGIN,
    FitData,
    FitDefinition,
    RunNow,
    accent_drawn,
    chart_plot,
    colours_of,
    contrast,
    descendants,
    fit_file,
    luminance,
    on_screen,
    plot_without_zones,
    program_style,
    stalled_session,
    tasks_at_once,
    tells_stalls,
    widget_tree,
    window,
    zone_marks,
    zone_marks_misplaced,
)

pytestmark = pytest.mark.needs_display

START = 1_100_000_000  # a time of the FIT protocol
HIKING, TRAINING = 17, 10
SESSION = FIT_SESSION
PLACED = FitDefinition(1, 20, ((253, 0x86), (0, 0x85), (1, 0x85), (3, 0x02)))
HEART = FIT_HEART_RECORD
NOTHING_READ = "The file of this activity could not be read"  # a title: no period


def hike(cut=None, bad_crc=False) -> bytes:
    return fit_file(PLACED, FitData(1, (START, 624_000_000, 250_000_000, 120)),
                    FitData(1, (START + 1, 624_000_100, 250_000_000, 121)),
                    SESSION, FitData(2, (START, HIKING, 0, 14_400_000, 13_800_000, 1_240_000,
                                         900, None, 1000, 128, 165, 740)),
                    cut=cut, bad_crc=bad_crc)


def workout() -> bytes:
    return fit_file(HEART, FitData(1, (START, 110)), FitData(1, (START + 1, 112)),
                    SESSION, FitData(2, (START, TRAINING, 0, 2_700_000, 2_700_000, 0, 320,
                                         None, None, 112, 151, None)))


def read_of(source="device", sport=HIKING, state="WHOLE", positions=True):
    """The row's activity (activities.Read) and what its summary says (`state` None: no FIT
    file)."""
    from openexpress import activities, fit

    found = None if state is None else fit.ActivitySummary(
        getattr(fit.FileState, state), start=START + FIT_EPOCH, sport=sport, timer_time=600.0,
        has_positions=positions)
    where = activities.Activity(activities.Source(source), "GARMIN/Activity/a.fit", "a.fit",
                                100, 1.0, None if source == "device" else datetime(2026, 1, 2))
    return activities.Read(where, found)


def a_window(data, *, busy=False):
    """A stand-in window with the real navigation: the list under it; reading gives `data`
    (bytes, None: not readable, an exception: raised)."""
    from gi.repository import Adw, Gtk

    navigation = Adw.NavigationView()
    the_list = Adw.NavigationPage(title="Device", tag="device", child=Gtk.Label())
    navigation.add(the_list)
    toplevel = Gtk.Window(child=navigation)

    def read_file(activity):
        if isinstance(data, Exception):
            raise data
        return data

    toasts = []
    win = window(navigation=navigation, toplevel=toplevel, busy=busy, _action_buttons=[],
                 run_task=RunNow(), toast=toasts.append,
                 activities=types.SimpleNamespace(read_file=read_file))
    win.toasts = toasts
    return win, the_list


def shown(win):
    return win.navigation.get_visible_page()


def seen(widget, page) -> bool:
    """Whether the widget would be seen on the page: it and every widget up to the page shown
    (a page of a Gtk.Stack that is not the visible one is not)."""
    while widget is not page:
        if not widget.get_visible() or not widget.get_child_visible():
            return False
        widget = widget.get_parent()
    return True


def labels(page) -> list[str]:
    """The words of the labels seen on the page (of a label with markup, its text)."""
    from gi.repository import Gtk

    return [w.get_text() for w in descendants(page) if isinstance(w, Gtk.Label) and seen(w, page)]


def status_texts(page) -> list[str]:
    from gi.repository import Adw

    return [t for w in descendants(page) if isinstance(w, Adw.StatusPage) and seen(w, page)
            for t in (w.get_title(), w.get_description()) if t]


def open_page(win, read):
    from openexpress.gui import activity_page

    activity_page.open_activity(win, read)
    return shown(win)


def test_a_row_opens_the_page_of_its_activity_and_reads_it():
    win, the_list = a_window(hike())
    page = open_page(win, read_of())
    assert page is not the_list and page.get_tag() == "activity"
    assert page.get_title() == "Hiking"
    (call,) = win.run_task.calls
    assert call.title == "Reading the Activity…" and call.in_page and call.device
    assert heading_of(page)[0] == "Hiking"
    assert numbers_of(page) == [(f"12.40{NB}km", "Distance"), ("3:50:00", "Time"),
                                (f"16:40{NB}/km", "Average Pace"), (f"740{NB}m", "Total Ascent")]
    assert f"128{NB}bpm average{NB}· 165{NB}bpm highest" in labels(page)


def test_back_returns_to_the_list():
    win, the_list = a_window(hike())
    open_page(win, read_of())
    win.navigation.pop()
    assert shown(win) is the_list


def test_the_gpx_button_in_the_header_exports_as_the_row_does(monkeypatch):
    from gi.repository import Adw, Gtk

    from openexpress.gui import activities_page

    exported = []
    monkeypatch.setattr(activities_page, "_export",
                        lambda win, read, button: exported.append(read))
    win, _the_list = a_window(hike())
    read = read_of()
    page = open_page(win, read)
    header = next(w for w in descendants(page) if isinstance(w, Adw.HeaderBar))
    (button,) = [w for w in descendants(header) if isinstance(w, Gtk.Button)
                 and w.get_tooltip_text() == "Export as GPX…"]
    button.emit("clicked")
    assert exported == [read]


def test_an_activity_without_positions_has_its_gpx_button_off():
    from gi.repository import Gtk

    win, _the_list = a_window(workout())
    page = open_page(win, read_of(sport=TRAINING, positions=False))
    (button,) = [w for w in descendants(page) if isinstance(w, Gtk.Button)
                 and w.get_tooltip_text() == "No GPS positions in this activity"]
    assert not button.get_sensitive()
    assert numbers_of(page) == [("45:00", "Time"), (f"320{NB}kcal", "Calories")]
    assert f"112{NB}bpm average{NB}· 151{NB}bpm highest" in labels(page)
    assert "Distance" not in labels(page)


def test_a_copy_in_a_backup_is_read_without_the_device():
    win, _the_list = a_window(hike())
    open_page(win, read_of(source="backup"))
    (call,) = win.run_task.calls
    assert not call.device


@pytest.mark.parametrize("fails", ["copy", "device", "no FIT file"])
def test_a_file_that_could_not_be_read_is_said_on_the_page(fails):
    """A copy in a backup that could not be read, an error of the device, a file that is no
    FIT file: the page says it, no error dialog (RunNow raises one)."""
    from openexpress.device.storage import DeviceError

    data = {"copy": None, "device": DeviceError("Cannot read GARMIN/Activity/a.fit: gone"),
            "no FIT file": b"not a FIT file at all"}[fails]
    win, _the_list = a_window(data)
    page = open_page(win, read_of())
    assert NOTHING_READ in status_texts(page)
    assert labels(page).count(f"12.40{NB}km") == 0


@pytest.mark.parametrize("state", ["still being written", "damaged", "no summary"])
def test_what_a_file_still_being_written_a_damaged_one_and_one_without_a_summary_say(state):
    data = {"still being written": hike(cut=len(hike()) - 40), "damaged": hike(bad_crc=True),
            "no summary": fit_file(HEART, FitData(1, (START, 110)))}[state]  # no session
    win, _the_list = a_window(data)
    page = open_page(win, read_of())
    if state == "damaged":  # its numbers, and under its heading that the file is damaged
        assert "Damaged file" in labels(page) and f"12.40{NB}km" in labels(page)
        assert modules(page)[:4] == ["heading", "damaged", "numbers", "map"]
    else:
        said = {"still being written": ["Still Being Written",
                                        "Unplug the device and plug it in again"],
                "no summary": ["No Summary", "This activity has no summary"]}[state]
        assert status_texts(page) == said


def test_while_another_task_runs_no_page_opens():
    win, the_list = a_window(hike(), busy=True)
    open_page(win, read_of())
    assert shown(win) is the_list and win.run_task.calls == []
    assert win.toasts == ["Another operation is in progress"]


def test_a_stall_while_the_activity_is_read_closes_the_page_with_the_device(monkeypatch):
    """No error dialog: the banner says it, and the page goes with the device."""
    from openexpress.device.gio_storage import GarminUsb
    from openexpress.device.storage import DeviceNotResponding
    from openexpress.gui.app import MainWindow

    tasks_at_once(monkeypatch)
    error = DeviceNotResponding.during("Cannot read GARMIN/Activity/a.fit")
    error.usb = GarminUsb("51b4", 3, 14)
    win, the_list = a_window(error)
    told = tells_stalls(win, monkeypatch)
    win.run_task = types.MethodType(MainWindow.run_task, win)
    win.session = stalled_session(GarminUsb("51b4", 3, 14), "Made-up watch", stalled=True)
    win.show_no_device = lambda: win.navigation.pop_to_page(the_list)
    open_page(win, read_of())
    assert told.errors == [] and shown(win) is the_list and win.session is None


def test_rows_open_their_activity_but_for_a_file_that_is_no_fit_file():
    from gi.repository import Gtk

    from openexpress.gui.activities_page import activity_row

    win, _the_list = a_window(hike())
    row = activity_row(win, read_of())
    assert row.get_activatable()
    assert "go-next-symbolic" in [w.get_icon_name() for w in descendants(row)
                                  if isinstance(w, Gtk.Image)]
    row.emit("activated")
    assert shown(win).get_tag() == "activity"
    unreadable = activity_row(win, read_of(state=None))
    assert not unreadable.get_activatable()


# --- the top of the page: its heading, shape, numbers, elevation and heart rate ---------------

NB = "\u00a0"


def content_of(page):
    """The page's content: the box of its modules, top to bottom."""
    from gi.repository import Adw

    from openexpress.gui.activity_page import CONTENT_WIDTH

    (clamp,) = [w for w in descendants(page) if isinstance(w, Adw.Clamp)
                and w.get_maximum_size() == CONTENT_WIDTH]
    return clamp.get_child()


def modules(page) -> list[str]:
    """The modules of the page, top to bottom, by what they are."""
    from gi.repository import Gtk

    from openexpress.gui import activity_map, activity_overview
    from openexpress.gui.activity_chart import ActivityChart
    from openexpress.gui.activity_details import DetailsList
    from openexpress.gui.activity_effect import EffectList
    from openexpress.gui.activity_laps import LapList
    from openexpress.gui.activity_zones import ZoneList

    kinds = [(activity_overview.Heading, "heading"), (activity_map.ActivityMap, "map"),
             (activity_overview.ShapeCard, "shape"), (activity_overview.NumbersCard, "numbers"),
             (activity_overview.ElevationSection, "elevation"), (ZoneList, "heart rate"),
             (ActivityChart, "chart"), (LapList, "laps"), (EffectList, "effect"),
             (DetailsList, "details")]
    found, child = [], content_of(page).get_first_child()
    while child is not None:
        name = next((n for kind, n in kinds if isinstance(child, kind)), None)
        if name is None and isinstance(child, Gtk.Label):
            name = {"Damaged file": "damaged"}.get(child.get_label(), child.get_label())
        found.append(name)
        child = child.get_next_sibling()
    return found


def heading_of(page) -> list[str]:
    """The title of the page's heading and the line under it."""
    from gi.repository import Gtk

    from openexpress.gui.activity_overview import Heading

    (found,) = [w for w in descendants(page) if isinstance(w, Heading)]
    return [w.get_label() for w in descendants(found) if isinstance(w, Gtk.Label)]


def numbers_of(page) -> list[tuple[str, str]]:
    """The numbers of the card on top, each its value and its name."""
    from gi.repository import Gtk

    from openexpress.gui.activity_overview import NumbersCard

    (card,) = [w for w in descendants(page) if isinstance(w, NumbersCard)]
    found = []
    for cell in card.cells:
        value, name = [w for w in descendants(cell) if isinstance(w, Gtk.Label)]
        found.append((value.get_text(), name.get_label()))
    return found


def section_words(section) -> tuple[str, str]:
    """The title of a section of the top and the words beside it."""
    return section.header.title.get_label(), section.said.get_label()


def walk_on_top(**fields):
    """The walk with its heart rate zones, training effect and details (made-up)."""
    import dataclasses

    data = with_details(with_effect(zoned(lapped_walk(), times=(0, 600, 3100, 3800, 2100,
                                                                 400))))
    return dataclasses.replace(data, **fields)


def test_the_page_of_a_file_from_its_heading_down(monkeypatch):
    """Its heading, its numbers, the map of its track, its elevation, its heart rate; then the
    chart, its laps, its training effect and its details."""
    from datetime import datetime

    win, page = page_of(monkeypatch, walk_on_top())
    assert modules(page) == ["heading", "numbers", "map", "elevation", "heart rate", "chart",
                             "laps", "effect", "details"]
    started = datetime.fromtimestamp(START + FIT_EPOCH)
    assert heading_of(page) == ["Walking", started.strftime(f"%Y-%m-%d{NB}· %H:%M")]
    assert numbers_of(page) == [(f"3.25{NB}km", "Distance"), ("43:20", "Time"),
                                (f"13:20{NB}/km", "Average Pace"), (f"10{NB}m", "Total Ascent")]
    (elevation,) = [w for w in descendants(page) if type(w).__name__ == "ElevationSection"]
    assert section_words(elevation) == ("Elevation", f"95{NB}m lowest{NB}· 105{NB}m highest")
    assert type(elevation.profile).__name__ == "ElevationProfile"
    assert elevation.profile.profile.by == "distance" and len(elevation.profile.profile.values) > 2
    zones = zone_section(page)
    assert section_words(zones) == ("Heart Rate Zones",
                                    f"105{NB}bpm average{NB}· 120{NB}bpm highest")


@pytest.mark.journal_answer
def test_after_an_update_from_before_the_journal_an_activity_s_page_has_its_new_look(monkeypatch):
    """No answer about the activity journal yet (settings.json as the release before the journal
    left it): the page of an activity is in its new look all the same, from its heading down."""
    from fakes import settings_before_the_journal

    from openexpress import activity_journal

    settings_before_the_journal()
    assert activity_journal.answered() is None
    _win, page = page_of(monkeypatch, walk_on_top())
    assert modules(page) == ["heading", "numbers", "map", "elevation", "heart rate", "chart",
                             "laps", "effect", "details"]


def test_the_share_of_each_zone_on_a_bar_and_the_rows_of_the_zones_under_it(monkeypatch):
    """On top of the section of the heart rate: one bar of the zones' shares in their colours,
    zone 1 first; the rows of the zones right under it, which say each zone, its colour and
    share: no legend under the bar."""
    from gi.repository import Gtk

    from openexpress.gui.activity_zones import ZONE_COLOURS, ZoneShares

    _win, page = page_of(monkeypatch, walk_on_top())
    zones = zone_section(page)
    (shares,) = [w for w in descendants(zones) if isinstance(w, ZoneShares)]
    assert shares.bar.parts == [(1, 0.06), (2, 0.31), (3, 0.38), (4, 0.21), (5, 0.04)]
    assert [c for c in shares.bar.colours] == list(ZONE_COLOURS[1:])
    assert shares.legend is None
    assert not [w for w in descendants(shares) if isinstance(w, Gtk.Label)]
    rows = [w for w in descendants(zones) if isinstance(w, Gtk.ListBoxRow)]
    assert rows[0].get_child() is shares and len(rows) == 7
    assert [row_texts(r)[0] for r in zones.rows] == ["Zone 5", "Zone 4", "Zone 3", "Zone 2",
                                                     "Zone 1", "Below Zone 1"]


def test_from_the_journal_the_bar_of_the_zones_with_its_legend(monkeypatch):
    """The journal keeps the time in each zone, never their bounds: no rows, so the bar has its
    legend under it, each zone's name and share."""
    from gi.repository import Gtk

    from openexpress.gui import activity_page
    from openexpress.gui.activity_zones import ZoneShares

    win, _the_list = a_window(b"")
    activity_page.open_from_journal(win, journal_line())
    zones = zone_section(shown(win))
    assert zones.rows == []
    (shares,) = [w for w in descendants(zones) if isinstance(w, ZoneShares)]
    assert shares.legend is not None
    legend = [w.get_label() for w in descendants(shares) if isinstance(w, Gtk.Label)]
    assert legend == [f"Zone{NB}1{NB}· 6%", f"Zone{NB}2{NB}· 31%", f"Zone{NB}3{NB}· 38%",
                      f"Zone{NB}4{NB}· 21%", f"Zone{NB}5{NB}· 4%"]


def test_the_time_below_zone_1_on_the_bar_only_when_there_is_some(monkeypatch):
    from openexpress.gui.activity_zones import ZoneShares

    _win, page = page_of(monkeypatch, zoned(lapped_walk(), times=(300, 300, 0, 0, 0, 0)))
    (shares,) = [w for w in descendants(zone_section(page)) if isinstance(w, ZoneShares)]
    assert shares.bar.parts == [(0, 0.5), (1, 0.5), (2, 0.0), (3, 0.0), (4, 0.0), (5, 0.0)]


def words_under_the_header(section) -> list[str]:
    """The words of a section of the top but those of its header."""
    from gi.repository import Gtk

    return [w.get_label() for w in descendants(section) if isinstance(w, Gtk.Label)
            and not w.is_ancestor(section.header)]


def test_the_whole_time_below_zone_1_said_in_one_sentence(monkeypatch):
    """No second in zones 1 to 5 (a slow walk): no bar and no rows of five zones of no time,
    one sentence with where zone 1 begins instead; the header (how the bounds were worked out,
    the average and highest heart rate) as ever."""
    from openexpress.gui.activity_zones import SharesBar, ZoneRow

    _win, page = page_of(monkeypatch, zoned(lapped_walk(), times=(2490, 0, 0, 0, 0, 0)))
    zones = zone_section(page)
    assert section_words(zones) == ("Heart Rate Zones",
                                    f"105{NB}bpm average{NB}· 120{NB}bpm highest")
    assert zones.header.description.get_label() == ("Bounds from the device: % of lactate "
                                                    "threshold (165 bpm)")
    assert not [w for w in descendants(zones) if isinstance(w, (SharesBar, ZoneRow))]
    assert words_under_the_header(zones) == ["The whole time below Zone 1 (below 120 bpm)"]


def test_from_the_journal_the_whole_time_below_zone_1_without_its_bound():
    """The journal keeps no bounds of the zones: the same sentence, without where zone 1
    begins; no bar and no legend of five zones of no time."""
    from openexpress.gui import activity_page
    from openexpress.gui.activity_zones import SharesBar, ZoneShares

    win, _the_list = a_window(b"")
    activity_page.open_from_journal(win, journal_line(zones=[2490, 0, 0, 0, 0, 0]))
    zones = zone_section(shown(win))
    assert section_words(zones)[0] == "Heart Rate Zones"
    assert not [w for w in descendants(zones) if isinstance(w, (SharesBar, ZoneShares))]
    assert words_under_the_header(zones) == ["The whole time below Zone 1"]


def test_without_a_track_the_numbers_first(monkeypatch):
    """A workout: no shape, its numbers under its heading."""
    win, _the_list = a_window(workout())
    page = open_page(win, read_of(sport=TRAINING, positions=False))
    assert modules(page)[:2] == ["heading", "numbers"]
    assert "map" not in modules(page)


def test_without_heart_rate_no_section_of_it(monkeypatch):
    _win, page = page_of(monkeypatch, walk_on_top(zones=None, avg_heart_rate=None,
                                                  max_heart_rate=None))
    assert "heart rate" not in modules(page)
    assert not any("bpm average" in t for t in labels(page))


def test_heart_rate_without_zones_its_average_and_highest(monkeypatch):
    """A file with a heart rate but no zones: the section of the heart rate, its words only."""
    _win, page = page_of(monkeypatch, walk_on_top(zones=None))
    zones = zone_section(page)
    assert section_words(zones) == ("Heart Rate", f"105{NB}bpm average{NB}· 120{NB}bpm highest")
    assert zones.rows == [] and zones.shares is None


def test_without_elevation_no_section_of_it(monkeypatch):
    import dataclasses

    data = walk_on_top()
    flat = dataclasses.replace(data, samples=tuple(dataclasses.replace(s, altitude=None)
                                                   for s in data.samples))
    _win, page = page_of(monkeypatch, flat)
    assert "elevation" not in modules(page)


STATUTE = ("statute", "statute", "statute")  # fit.Units of a device in miles and feet


def test_the_whole_page_in_the_units_of_the_device(monkeypatch):
    """A device in statute units: its numbers, the lowest and the highest point, the chart's
    axis and cursor, the legend of the track's colours, its laps and its details in miles and
    feet; none of it in kilometres or metres."""
    from openexpress import fit

    _win, page = page_of(monkeypatch, with_details(walk_on_top(units=fit.Units(*STATUTE))))
    assert numbers_of(page) == [(f"2.02{NB}mi", "Distance"), ("43:20", "Time"),
                                (f"21:27{NB}/mi", "Average Pace"), (f"33{NB}ft", "Total Ascent")]
    (elevation,) = [w for w in descendants(page) if type(w).__name__ == "ElevationSection"]
    assert section_words(elevation)[1] == f"312{NB}ft lowest{NB}· 344{NB}ft highest"
    lap = f"0.62 mi{NB}· 13:18{NB}· 21:27 /mi{NB}· 100 bpm"  # 1 km at 1.25 m/s
    assert row_texts(lap_rows(page)[0]) == ["Lap 1", lap]
    shown = detail_section(page)
    details = dict((r.get_title(), r.value.get_label()) for r in shown.rows)
    assert details["Total Descent"] == "39 ft"
    assert details["Average Moving Pace"] == "21:26 /mi"
    chart = chart_of(page)
    legend = map_of(page).legend
    chart.show("pace")
    map_buttons(page)[2].emit("clicked")  # Pace under the map
    chart.area.place(600)
    assert chart.value_label.get_label().endswith(" /mi")
    assert legend.low.get_label().endswith(" /mi") and legend.high.get_label().endswith(" /mi")
    reading = elevation.said.get_label()  # the profile has the cursor placed on the chart
    assert re.fullmatch(rf"0\.[0-9]{{2}}{NB}mi{NB}· 3[1-4][0-9]{NB}ft", reading), reading
    from openexpress.gui import activity_chart, activity_profile

    assert activity_chart.chart_unit("elevation", elevation.profile.profile.units) == "ft"
    assert all(activity_profile.tick_text(elevation.profile.profile, v, 0.5).endswith(" mi")
               for v in (0, 0.5, 1.0))
    shown_words = [t for t in labels(page) if " km" in t or " m " in t or t.endswith(" m")
                   or "/km" in t or "km/h" in t]
    assert shown_words == []


def test_a_device_in_miles_splits_an_activity_without_laps_into_miles(monkeypatch):
    """No laps kept and at least two miles long: a row of each mile worked out from the
    records, the last one shorter."""
    import dataclasses

    from openexpress import fit

    data = lapped_walk(device_laps=False)
    _win, page = page_of(monkeypatch, dataclasses.replace(data, units=fit.Units(*STATUTE)))
    assert "Miles" in labels(page) and "Kilometres" not in labels(page)
    rows = lap_rows(page)
    assert [r.get_title() for r in rows] == ["Mile 1", "Mile 2", "Mile 3"]
    first, last = (row_texts(r)[1] for r in (rows[0], rows[-1]))
    assert first.startswith(f"1.00 mi{NB}· ") and " /mi" not in first  # its pace is its time
    assert last.startswith(f"0.02 mi{NB}· ")


def test_a_device_in_miles_shorter_than_two_miles_has_no_splits(monkeypatch):
    """3 km (1.86 miles) without laps: not two miles long, no rows; a device in kilometres
    would have three."""
    import dataclasses

    from openexpress import fit

    data = lapped_walk(device_laps=False, metres=3000)
    _win, page = page_of(monkeypatch, dataclasses.replace(data, units=fit.Units(*STATUTE)))
    assert lap_list(page) is None


def test_the_header_bar_keeps_the_back_arrow_and_the_export_its_title_on_the_page(monkeypatch):
    """While the file is read the header bar says the sport; once read, the heading of the
    page says the kind, and the header bar keeps only the back arrow and the export."""
    from gi.repository import Adw

    win, page = page_of(monkeypatch, walk_on_top())
    (header,) = [w for w in descendants(page) if isinstance(w, Adw.HeaderBar)]
    assert not header.get_show_title()
    loading, _the_list = a_window(RuntimeError("never read"))
    loading.run_task = lambda *args, **kwargs: None
    waiting = open_page(loading, read_of())
    (header,) = [w for w in descendants(waiting) if isinstance(w, Adw.HeaderBar)]
    assert header.get_show_title() and waiting.get_title() == "Hiking"


def test_the_rest_time_of_a_strength_workout_once_in_its_card(monkeypatch):
    """The card of a strength workout says its rest time: the details, which repeat nothing the
    top says, leave it out."""
    _win, page = page_of(monkeypatch, made_up(sport=TRAINING, sub_sport=20, timer_time=2700.0,
                                              elapsed_time=2900.0, calories=320,
                                              rest_time=600.0), sport=TRAINING)
    assert ("10:00", "Rest Time") in numbers_of(page)
    shown = detail_section(page)
    assert [r.get_title() for r in shown.rows] == ["Elapsed Time"]


def test_no_card_of_numbers_without_a_number(monkeypatch):
    """A file whose sessions give a heart rate alone: no empty card, its heart rate."""
    _win, page = page_of(monkeypatch, made_up(sport=TRAINING, avg_heart_rate=120,
                                              max_heart_rate=150), sport=TRAINING)
    assert modules(page)[:2] == ["heading", "heart rate"]


def test_the_page_is_named_as_its_heading_once_read(monkeypatch):
    """The page's own title (for a screen reader, and the window's navigation) is the kind its
    heading says, with its sub sport, once the file is read."""
    _win, page = page_of(monkeypatch, made_up(sport=TRAINING, sub_sport=20, timer_time=600.0),
                         sport=TRAINING)
    assert heading_of(page)[0] == "Strength training" == page.get_title()


@pytest.mark.parametrize("description", [None, "Bounds from the device: your own"],
                         ids=["title", "description"])
def test_a_section_s_header_with_room_is_placed_as_libadwaita_s(description):
    """With room for its words beside the title, a section's own header puts its title, its
    description, the words and what follows it where libadwaita's group puts its header (its
    suffix) and its rows."""
    from fakes import iterate
    from gi.repository import Adw, Gtk

    from openexpress.gui.activity_zones import SectionHeader
    from openexpress.i18n import caption

    said = ("148 bpm average", "176 bpm highest")
    group = Adw.PreferencesGroup(title="Heart Rate Zones", description=description)
    suffix = Gtk.Label(label=caption(*said), valign=Gtk.Align.END)
    suffix.add_css_class("caption")
    group.set_header_suffix(suffix)
    theirs_after = Gtk.Box(height_request=50)
    group.add(theirs_after)
    ours = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    header = SectionHeader("Heart Rate Zones", description, said)
    ours.append(header)
    ours.append(Gtk.Box(height_request=50))
    windows = [Gtk.Window(child=w, default_width=800, default_height=300) for w in (group, ours)]
    for shown_window in windows:
        shown_window.present()
    iterate(0.3)

    def places(root, title, words, after):
        found = []
        for w in (title, words, after):
            bounds = w.compute_bounds(root)[1]
            found.append((round(bounds.get_x()), round(bounds.get_y()),
                          round(bounds.get_x() + bounds.get_width())))
        return found

    (title,) = [w for w in descendants(group) if isinstance(w, Gtk.Label)
                and w.get_label() == "Heart Rate Zones"]
    theirs = places(group, title, suffix, theirs_after)
    mine = places(ours, header.title, header.said, ours.get_last_child())
    if description:
        (theirs_said,) = [w for w in descendants(group) if isinstance(w, Gtk.Label)
                          and w.get_label() == description]
        theirs.append(round(theirs_said.compute_bounds(group)[1].get_y()))
        mine.append(round(header.description.compute_bounds(ours)[1].get_y()))
    for shown_window in windows:
        shown_window.destroy()
    assert mine == theirs


SPORT_OF_GROUP = {"foot": 1, "cycling": 2, "water": 5, "winter": 12, "training": 10,
                  "others": 0}  # a FIT sport of each group of gui/sports.py


def drawn(widget) -> bytes:
    """The widget as drawn: its pixels, row by row, 4 bytes each (red, green, blue, alpha)."""
    from gi.repository import Gdk, Graphene, Gtk

    width, height = widget.get_width(), widget.get_height()
    snapshot = Gtk.Snapshot()
    Gtk.WidgetPaintable.new(widget).snapshot(snapshot, width, height)
    texture = widget.get_native().get_renderer().render_texture(
        snapshot.to_node(), Graphene.Rect().init(0, 0, width, height))
    downloader = Gdk.TextureDownloader.new(texture)
    downloader.set_format(Gdk.MemoryFormat.R8G8B8A8)
    data, stride = downloader.download_bytes()
    assert stride == 4 * width
    return data.get_data()


def colours_drawn(widget) -> dict[str, int]:
    """The widget as drawn: how many of its opaque pixels are in the colour of each group of
    sports (cairo may round a colour by one)."""
    from openexpress.gui import sports

    groups = {}
    for group, colour in sports.COLOURS.items():
        exact = rgba(colour)
        red, green, blue = (round(c * 255) for c in (exact.red, exact.green, exact.blue))
        for r in (-1, 0, 1):
            for g in (-1, 0, 1):
                for b in (-1, 0, 1):
                    groups[(red + r, green + g, blue + b)] = group
    data = drawn(widget)
    counts = dict.fromkeys(sports.COLOURS, 0)
    for i in range(0, len(data), 4):
        if data[i + 3] == 255:
            group = groups.get((data[i], data[i + 1], data[i + 2]))
            if group is not None:
                counts[group] += 1
    return counts


@pytest.mark.parametrize("dark", [False, True])
def test_the_shape_from_the_journal_in_the_colour_of_its_sport_as_on_its_tile(dark):
    """The page of an activity from the journal draws its shape in the colour of its sport's
    group (gui/sports.py), as its tile on the Activities page does: for every group, in
    either style."""
    from fakes import iterate
    from gi.repository import Adw, Gtk

    from openexpress.gui import activities_since, activity_overview, activity_page, sports

    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT)
    try:
        for group, sport in SPORT_OF_GROUP.items():
            assert sports.sport_group(sport) == group
            line = journal_line(sport=sport, sub_sport=None)
            tile = activities_since._shape(line)
            holder = Gtk.Window(child=tile, default_width=300, default_height=200)
            holder.present()
            win, _the_list = a_window(b"")
            win.toplevel.set_default_size(600, 900)
            win.toplevel.present()
            activity_page.open_from_journal(win, line)
            iterate(0.2)
            (card,) = [w for w in descendants(shown(win))
                       if isinstance(w, activity_overview.ShapeCard)]
            on_tile, on_page = colours_drawn(tile), colours_drawn(card.area)
            holder.destroy()
            win.toplevel.destroy()
            assert on_tile[group] > 200 and max(on_tile, key=on_tile.get) == group, on_tile
            assert on_page[group] > 200 and max(on_page, key=on_page.get) == group, on_page
    finally:
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)


@pytest.mark.parametrize("dark", [False, True])
def test_the_start_of_a_shape_from_the_journal_is_marked_as_on_the_map(dark):
    """The shape of an activity from the journal marks its start with the marker of the start
    on the map of a file (gui/activity_map.py), pixel for pixel, and it is seen on the track in
    the colour of every group of sports and on the card around it, in either style: where the
    track leaves it, its ring differs from the track by at least 3:1 (WCAG, for what is not
    text), and so does its outline from the card."""
    import math

    import cairo
    from fakes import iterate
    from gi.repository import Adw, Gtk

    from openexpress.gui import activity_map, activity_overview, sports

    size = activity_map.END_SIZE
    reference = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    activity_map._draw_end(None, cairo.Context(reference), size, size, "start")
    reference.flush()
    marker, stride = bytes(reference.get_data()), reference.get_stride()  # BGRA, premultiplied
    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT)
    try:
        for group in sports.COLOURS:
            # A straight track eastwards: its start on the left, half way down the card.
            card = activity_overview.ShapeCard([(0, 500), (1000, 500)], group)
            holder = Gtk.Box()
            holder.add_css_class("background")  # the page's background under the card
            holder.append(card)
            window = Gtk.Window(child=holder, default_width=400, default_height=400)
            window.present()
            iterate(0.2)
            width = holder.get_width()
            data = drawn(holder)
            bounds = card.area.compute_bounds(holder)[1]
            x0 = round(bounds.get_x()) + activity_overview.SHAPE_PADDING
            y0 = round(bounds.get_y()) + card.area.get_height() // 2
            window.destroy()

            def at(x: float, y: float, data=data, width=width) -> str:
                i = (math.floor(y) * width + math.floor(x)) * 4
                return "#" + bytes(data[i:i + 3]).hex()

            unlike = 0
            for my in range(size):
                for mx in range(size):
                    j = my * stride + mx * 4
                    if marker[j + 3] == 255:
                        want = (marker[j + 2], marker[j + 1], marker[j])
                        got = bytes.fromhex(at(x0 - size / 2 + mx, y0 - size / 2 + my)[1:])
                        unlike += max(abs(a - b) for a, b in zip(want, got)) > 2
            rim = [r / 2 for r in range(size - 8, size + 1)]  # from the middle's edge out

            def seen(against: str, steps, at=at, x0=x0, y0=y0, rim=rim) -> float:
                return max(contrast(at(x0 + r * math.cos(2 * math.pi * s / 16),
                                       y0 + r * math.sin(2 * math.pi * s / 16)), against)
                           for s in steps for r in rim)

            track, around = at(x0 + size, y0), at(x0 - size, y0)  # east: on it; west: the card
            on_track, on_card = seen(track, [0]), seen(around, range(16))
            colour = rgba(sports.COLOURS[group])
            wanted = [round(c * 255) for c in (colour.red, colour.green, colour.blue)]
            on_it = max(abs(a - b) for a, b in zip(bytes.fromhex(track[1:]), wanted)) <= 2
            assert (group, on_it, unlike, on_track >= NON_TEXT_CONTRAST,
                    on_card >= NON_TEXT_CONTRAST) == (
                group, True, 0, True, True), (on_track, on_card)
    finally:
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)


def test_the_bar_of_the_zones_and_its_legend_take_no_focus(monkeypatch):
    """Nothing of the bar of the zones nor of its legend (from the journal) can be done: Tab
    never stops there."""
    from openexpress.gui import activity_page
    from openexpress.gui.activity_zones import ZoneShares

    _win, page = page_of(monkeypatch, walk_on_top())
    win, _the_list = a_window(b"")
    activity_page.open_from_journal(win, journal_line())
    for shown_page in (page, shown(win)):
        (shares,) = [w for w in descendants(shown_page) if isinstance(w, ZoneShares)]
        assert not [w for w in [shares, *descendants(shares)] if w.get_focusable()]


def test_the_numbers_take_no_click_nor_focus(monkeypatch):
    """The card of numbers only says them: nothing in it is a button or takes the focus."""
    from gi.repository import Gtk

    from openexpress.gui.activity_overview import NumbersCard

    _win, page = page_of(monkeypatch, walk_on_top())
    (card,) = [w for w in descendants(page) if isinstance(w, NumbersCard)]
    assert not [w for w in descendants(card) if isinstance(w, Gtk.Button) or w.get_focusable()]


# --- each state of the page: its pattern, and the same drawn again -----------------------------

ACTIVITY_PATTERN = Path(__file__).parent / "data" / "activity_page_tree.json"
WRITE_ACTIVITY = "OPENEXPRESS_WRITE_ACTIVITY_TREE"  # to draw the pattern again, on its commit
ACTIVITY_STATES = ("walk", "statute", "no-heart-rate", "pool", "strength", "workout", "damaged",
                   "still-being-written", "no-summary", "not-read", "journal",
                   "journal-no-track")


@pytest.fixture
def in_warsaw(monkeypatch):
    """The page's times in one zone wherever the tests run."""
    monkeypatch.setenv("TZ", "Europe/Warsaw")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def made_up(**fields):
    from openexpress import fit

    return fit.ActivityData(fit.FileState.WHOLE, start=START + FIT_EPOCH, **fields)


def journal_line(**fields) -> dict:
    """A made-up line of the activity journal: a run with its shape, profile and zones."""
    line = {"v": 1, "kind": "activity", "key": "made up", "file": {"name": "a.fit", "size": 1},
            "from": "device", "start": START + FIT_EPOCH, "utc_offset": 3600, "sport": 1,
            "sub_sport": 3, "timer_time": 10_268.0, "elapsed_time": 10_400.0,
            "distance": 21_300.0, "ascent": 640, "min_altitude": 38.0, "max_altitude": 212.0,
            "avg_heart_rate": 148, "max_heart_rate": 176,
            "zones": [0, 600, 3100, 3800, 2100, 400], "avg_speed": None, "calories": 1500,
            "has_track": True, "has_heart_rate": True,
            "units": {"distance": "metric", "elevation": "metric", "speed": "metric"},
            "shape": {"width": 900, "height": 400,
                      "points": [[0, 300], [250, 0], [600, 400], [1000, 100], [0, 300]]},
            "profile": [40, 80, 212, 150, 38]}
    line.update(fields)
    return line


def state_window(state: str, monkeypatch):
    """A window and how to open the page in `state` in it (again and again)."""
    from openexpress import fit
    from openexpress.gui import activity_page

    # What a window's file holds: its own made-up data when it has some, else its file read.
    real = getattr(activity_page._data, "real", activity_page._data)

    def data_of(found, activity):
        made = getattr(found, "made_up", None)
        return made if made is not None else real(found, activity)
    data_of.real = real
    monkeypatch.setattr(activity_page, "_data", data_of)
    files = {"workout": workout(), "damaged": hike(bad_crc=True),
             "still-being-written": hike(cut=len(hike()) - 40),
             "no-summary": fit_file(HEART, FitData(1, (START, 110))), "not-read": None}
    if state in files:
        win, _the_list = a_window(files[state])
        sport = TRAINING if state == "workout" else HIKING
        return win, lambda: open_page(win, read_of(sport=sport, positions=state != "workout"))
    if state.startswith("journal"):
        line = journal_line() if state == "journal" else journal_line(
            sport=10, sub_sport=20, distance=None, timer_time=2700.0, ascent=None,
            min_altitude=None, max_altitude=None, has_track=False, shape=None, profile=None,
            calories=320)
        win, _the_list = a_window(b"")

        def journal():
            activity_page.open_from_journal(win, line)
            return shown(win)
        return win, journal
    data = {"walk": walk_on_top(), "no-heart-rate": walk_on_top(
                zones=None, avg_heart_rate=None, max_heart_rate=None),
            "statute": walk_on_top(units=fit.Units("statute", "statute", "statute")),
            "pool": made_up(sport=5, sub_sport=17, timer_time=1800.0, elapsed_time=1900.0,
                            distance=1500.0, avg_heart_rate=130, max_heart_rate=150),
            "strength": made_up(sport=10, sub_sport=20, timer_time=2700.0, elapsed_time=2900.0,
                                calories=320, rest_time=600.0, avg_heart_rate=112,
                                max_heart_rate=151, zones=fit.HeartRateZones(
                                    times=(300.0, 900.0, 1200.0, 300.0, 0.0, 0.0),
                                    bounds=ZONE_BOUNDS))}[state]
    win, _the_list = a_window(b"")
    win.activities.made_up = data
    return win, lambda: open_page(win, read_of(sport=data.sport,
                                               positions=bool(data.samples)))


def activity_tree(page) -> dict:
    """What the page shows: its title and tag, whether its header bar says the title and the
    tooltips of its buttons, which of its views; its content's widgets (of the map, the map
    alone: libshumate's inner widgets change with its version) or its message."""
    from gi.repository import Adw, Gtk

    from openexpress.gui import activity_map

    (header,) = [w for w in descendants(page) if isinstance(w, Adw.HeaderBar)]
    stack = next(w for w in descendants(page) if isinstance(w, Gtk.Stack))
    tree = {"title": page.get_title(), "tag": page.get_tag(),
            "header title": header.get_show_title(),
            "buttons": [w.get_tooltip_text() for w in descendants(header)
                        if isinstance(w, Gtk.Button) and w.get_tooltip_text()],
            "shown": stack.get_visible_child_name()}
    if tree["shown"] == "content":
        opaque = (activity_map.Shumate.Map,) if activity_map.Shumate is not None else ()
        tree["content"] = widget_tree(content_of(page), opaque)
    else:
        tree["status"] = widget_tree(stack.get_visible_child())
    return tree


def test_each_state_of_the_page_is_its_pattern(monkeypatch, in_warsaw):
    """Of a file and from the journal, with and without a track, a heart rate, a distance;
    in statute units; damaged, still being written, without a summary, not read
    (tests/data/activity_page_tree.json)."""
    drawn = {}
    for state in ACTIVITY_STATES:
        _win, page_in = state_window(state, monkeypatch)
        drawn[state] = activity_tree(page_in())
    if os.environ.get(WRITE_ACTIVITY):
        ACTIVITY_PATTERN.write_text(json.dumps(drawn, indent=1, ensure_ascii=False) + "\n",
                                    encoding="utf-8")
        pytest.fail(f"pattern written ({WRITE_ACTIVITY}), nothing compared")
    pattern = json.loads(ACTIVITY_PATTERN.read_text(encoding="utf-8"))
    assert sorted(pattern) == sorted(ACTIVITY_STATES)
    for state in ACTIVITY_STATES:
        assert drawn[state] == pattern[state], state


def test_each_state_opened_again_in_its_window_is_the_same(monkeypatch, in_warsaw):
    """Each state opened, back, and opened again in the same window: the same tree."""
    for state in ACTIVITY_STATES:
        win, page_in = state_window(state, monkeypatch)
        first = activity_tree(page_in())
        win.navigation.pop()
        assert activity_tree(page_in()) == first, state


# --- the chart -------------------------------------------------------------------------------

WALKING = 11
# timestamp, position, enhanced altitude, heart rate, distance, enhanced speed
WALK_RECORD = FitDefinition(1, 20, ((253, 0x86), (0, 0x85), (1, 0x85), (78, 0x86), (3, 0x02),
                                    (5, 0x86), (73, 0x86)))


def walk() -> bytes:
    """Two minutes of a walk, a record each second: heart rate from 100 to 119 bpm and again,
    the elevation up from 100 m by 0.1 m a second, 1.2 m/s."""
    records = [FitData(1, (START + s, 624_000_000 + s * 10, 250_000_000,
                           round((100 + s * 0.1 + 500) * 5), 100 + s % 20, round(s * 120),
                           1200)) for s in range(120)]
    return fit_file(WALK_RECORD, *records, SESSION,
                    FitData(2, (START, WALKING, 0, 120_000, 119_000, 14_280, 30, None, 1200, 110,
                                119, 12)))


def heart_only() -> bytes:
    return fit_file(HEART, *(FitData(1, (START + s, 100 + s)) for s in range(30)), SESSION,
                    FitData(2, (START, TRAINING, 0, 30_000, 30_000, 0, 5, None, None, 115, 129,
                                None)))


def chart_of(page):
    from openexpress.gui.activity_chart import ActivityChart

    found = [w for w in descendants(page) if isinstance(w, ActivityChart)]
    return found[0] if found else None


def switch_of(page) -> list:
    """The buttons of the chart's switch (not those of the series under the map)."""
    from gi.repository import Gtk

    from openexpress.gui.activity_map import ActivityMap

    return [w for w in descendants(page) if isinstance(w, Gtk.ToggleButton)
            and w.get_ancestor(ActivityMap) is None]


def test_the_chart_of_a_walk_switches_between_what_it_has():
    """Heart rate first; the switch shows the pace in its place; the elevation is not on it (it
    has its own profile)."""
    win, _the_list = a_window(walk())
    page = open_page(win, read_of(sport=WALKING))
    buttons = switch_of(page)
    assert [b.get_label() for b in buttons] == ["Heart rate", "Pace"]
    assert [b.get_active() for b in buttons] == [True, False]
    chart = chart_of(page)
    assert chart.area.series.kind == "heart rate" and chart.value_label.get_label() == ""
    buttons[1].set_active(True)
    assert chart.area.series.kind == "pace"
    assert [b.get_active() for b in buttons] == [False, True]


def test_one_series_has_its_name_in_place_of_the_switch():
    win, _the_list = a_window(heart_only())
    page = open_page(win, read_of(sport=TRAINING, positions=False))
    assert switch_of(page) == [] and chart_of(page).area.series.kind == "heart rate"
    assert "Heart rate" in labels(chart_of(page))


def test_without_heart_rate_elevation_or_speed_no_chart_but_a_line():
    win, _the_list = a_window(workout())  # its records: heart rate only…
    page = open_page(win, read_of(sport=TRAINING, positions=False))
    assert chart_of(page) is not None
    positions = fit_file(PLACED, *(FitData(1, (START + s, 624_000_000 + s, 250_000_000, None))
                                   for s in range(3)),
                         SESSION, FitData(2, (START, HIKING, 0, 14_400_000, 13_800_000, 1_240_000,
                                              900, None, 1000, None, None, 740)))
    win, _the_list = a_window(positions)  # …positions only: nothing to chart
    page = open_page(win, read_of())
    assert chart_of(page) is None
    assert "No heart rate, elevation or speed in this activity" in labels(page)


def controllers(widget, kind):
    model = widget.observe_controllers()
    return next(c for c in (model.get_item(i) for i in range(model.get_n_items()))
                if isinstance(c, kind))


def cursor_time(text: str) -> int:
    minutes, seconds = text.split(" ", 1)[0].split(":")
    return int(minutes) * 60 + int(seconds)


def test_the_cursor_by_click_drag_and_the_arrow_keys():
    """A click puts it where it is, a drag moves it, the arrows and Home and End too; another
    series keeps its place."""
    from gi.repository import Gdk, GLib, Gtk

    win, _the_list = a_window(walk())
    page = open_page(win, read_of(sport=WALKING))
    win.toplevel.set_default_size(1000, 700)
    win.toplevel.present()
    try:
        chart = chart_of(page)
        area = chart.area
        for _ in range(500):
            if area.get_width() > 0:
                break
            GLib.MainContext.default().iteration(False)
        drag = controllers(area, Gtk.GestureDrag)
        keys = controllers(area, Gtk.EventControllerKey)
        said = chart.value_label.get_label

        drag.emit("drag-begin", area.get_width() / 2, 100)
        middle = cursor_time(said())
        assert 40 <= middle <= 80 and said().endswith(" bpm")
        for _ in range(50):
            GLib.MainContext.default().iteration(False)
        value = chart.value_label.compute_bounds(chart)[1]
        switch = switch_of(page)[0].compute_bounds(chart)[1]
        assert value.get_y() < switch.get_y() + switch.get_height()  # beside it, wide
        drag.emit("drag-update", area.get_width() / 4, 0)
        assert cursor_time(said()) > middle + 15
        before = cursor_time(said())
        assert keys.emit("key-pressed", Gdk.KEY_Left, 0, Gdk.ModifierType(0))
        assert cursor_time(said()) < before
        keys.emit("key-pressed", Gdk.KEY_Home, 0, Gdk.ModifierType(0))
        assert said() == "0:00 · 100 bpm"
        keys.emit("key-pressed", Gdk.KEY_End, 0, Gdk.ModifierType(0))
        assert said() == "1:59 · 119 bpm"
        switch_of(page)[1].set_active(True)
        assert said().startswith("1:59\u00a0· ") and said().endswith(" /km")
    finally:
        win.toplevel.destroy()


def test_the_chart_draws_each_series_with_its_cursor():
    """Each series its line in the accent colour; the cursor adds to the picture."""
    import cairo

    from openexpress.gui import activity_chart, activity_colours

    win, _the_list = a_window(walk())
    page = open_page(win, read_of(sport=WALKING))
    chart = chart_of(page)

    def drawn(cursor) -> bytes:
        chart.area.cursor = cursor
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 600, 200)
        activity_chart._draw(chart.area, cairo.Context(surface), 600, 200)
        surface.flush()
        return bytes(surface.get_data())

    accent = activity_colours.accent_colour()
    line = [c * 255 for c in (accent.blue, accent.green, accent.red)]  # as cairo keeps a pixel
    for button in switch_of(page):
        button.set_active(True)
        plain, with_cursor = drawn(None), drawn(60)
        of_the_line = sum(1 for i in range(0, len(plain), 4) if plain[i + 3] == 255
                          and all(abs(plain[i + k] - line[k]) <= 1 for k in range(3)))
        assert of_the_line > 100, button.get_label()
        assert with_cursor != plain, button.get_label()


def closed_and_collected(win) -> None:
    """Back to the list, the stand-in letting go of what the window does not keep, and the
    garbage collected."""
    import gc

    from gi.repository import GLib

    win.navigation.pop()
    win.run_task.calls.clear()  # the stand-in keeps every task; the window keeps none
    win._action_buttons.clear()  # what the window drops as its pages are drawn again
    for _ in range(3):
        gc.collect()
        while GLib.main_context_default().iteration(False):
            pass


def test_the_page_and_its_chart_are_released_once_closed():
    """No handler of the chart holds its widget or a sibling: back to the list, they go."""
    win, _the_list = a_window(walk())
    page = open_page(win, read_of(sport=WALKING))
    chart = chart_of(page)
    switch_of(page)[1].set_active(True)
    chart.area.place(30)
    gone = []
    chart.area.weak_ref(lambda: gone.append("chart"))
    page.weak_ref(lambda: gone.append("page"))
    del chart, page
    closed_and_collected(win)
    assert sorted(gone) == ["chart", "page"]


# --- the map ---------------------------------------------------------------------------------

def note_shown(page) -> bool:
    """Whether the map's note says what the tile server would learn."""
    return any("server then learns the area of each activity you open" in text
               for text in labels(page))


def map_of(page):
    from openexpress.gui.activity_map import ActivityMap

    found = [w for w in descendants(page) if isinstance(w, ActivityMap)]
    return found[0] if found else None


def tile_layers(widget) -> list:
    from gi.repository import Shumate

    from openexpress.gui.activity_map import TileLayer

    return [w for w in descendants(widget) if isinstance(w, (TileLayer, Shumate.MapLayer))]


def show_the_map_button(page):
    from gi.repository import Gtk

    found = [w for w in descendants(page) if isinstance(w, Gtk.Button)
             and w.get_label() == "Show the Map" and seen(w, page)]
    return found[0] if found else None


@pytest.fixture
def no_tile_server(monkeypatch):
    """Tiles asked are answered at once, never by a server: what was asked in `asked`."""
    from openexpress.gui import activity_map

    asked = []

    def fetch(url, etag):
        asked.append(url)
        return activity_map.Fetched(404, None, None, 0)

    monkeypatch.setattr(activity_map, "_fetch", fetch)
    return asked


def test_before_the_yes_the_track_is_on_a_plain_background_with_the_note(no_tile_server):
    """No tile layer, so nothing is asked of OpenStreetMap: the track on a grid, the words
    that there is no map under it; the note and its button say what turning the tiles on does;
    no attribution without tiles."""
    from openexpress.gui.activity_map import GridLayer

    win, _the_list = a_window(walk())
    page = open_page(win, read_of(sport=WALKING))
    shown = map_of(page)
    assert shown is not None and tile_layers(shown) == [] and shown.tiles is None
    assert isinstance(shown.map.get_first_child(), GridLayer)  # the lowest layer
    assert seen(shown.shape_only, page)
    assert shown.shape_only.get_label() == "Shape only, no map underneath"
    assert note_shown(page) and show_the_map_button(page) is not None
    assert not shown.attribution.get_visible()
    assert no_tile_server == []


def test_show_the_map_turns_the_tiles_on_for_the_program(no_tile_server):
    """Once for the program: the next activity has its tiles at once."""
    from openexpress.gui.activity_map import COPYRIGHT_URL
    from openexpress.gui.gui_settings import load_gui_settings

    win, _the_list = a_window(walk())
    page = open_page(win, read_of(sport=WALKING))
    show_the_map_button(page).emit("clicked")
    shown = map_of(page)
    assert load_gui_settings().get("map_tiles") is True
    assert len(tile_layers(shown)) == 1 and not note_shown(page)
    assert not seen(shown.shape_only, page)  # a map under the track now
    assert shown.attribution.get_visible()
    assert COPYRIGHT_URL in shown.attribution.get_label()
    assert "© OpenStreetMap contributors" in shown.attribution.get_label()
    win, _the_list = a_window(walk())
    page = open_page(win, read_of(sport=WALKING))
    assert len(tile_layers(map_of(page))) == 1 and show_the_map_button(page) is None


def test_the_yes_is_taken_back_in_preferences(no_tile_server):
    """The switch in Preferences: off, the map open now loses its tiles and the note is back."""
    from gi.repository import Adw

    from openexpress.gui.activity_map import set_tiles
    from openexpress.gui.gui_settings import load_gui_settings
    from openexpress.gui.preferences import maps_group

    set_tiles(True)
    win, _the_list = a_window(walk())
    page = open_page(win, read_of(sport=WALKING))
    group = maps_group(win)
    (row,) = [w for w in descendants(group) if isinstance(w, Adw.SwitchRow)]
    assert row.get_title() == "Streets and Terrain From OpenStreetMap" and row.get_active()
    assert row.get_subtitle() == ("The OpenStreetMap server learns the area of each activity "
                                  "you open")
    assert not seen(map_of(page).shape_only, page)
    row.set_active(False)
    assert load_gui_settings().get("map_tiles") is False
    assert tile_layers(map_of(page)) == [] and note_shown(page)
    assert seen(map_of(page).shape_only, page)


def test_an_activity_without_positions_has_no_map():
    win, _the_list = a_window(heart_only())
    page = open_page(win, read_of(sport=TRAINING, positions=False))
    assert map_of(page) is None
    assert not [t for t in labels(page) if "map" in t.lower()]


def test_without_libshumate_a_line_says_what_is_missing(monkeypatch):
    from openexpress.gui import activity_map

    monkeypatch.setattr(activity_map, "Shumate", None)
    win, _the_list = a_window(walk())
    page = open_page(win, read_of(sport=WALKING))
    assert map_of(page) is None
    assert "The map needs the libshumate library, which is not installed" in labels(page)


def test_a_libshumate_too_old_for_tiles_keeps_the_plain_track(monkeypatch, no_tile_server):
    """It cannot ask tiles as openExpress: no button, no tiles even with the yes, a line."""
    from openexpress.gui import activity_map

    monkeypatch.setattr(activity_map, "can_ask", lambda: False)
    activity_map.set_tiles(True)
    win, _the_list = a_window(walk())
    page = open_page(win, read_of(sport=WALKING))
    shown = map_of(page)
    assert shown is not None and tile_layers(shown) == [] and show_the_map_button(page) is None
    assert ("The map needs a newer libshumate library to show streets and terrain"
            in labels(page))


def test_no_map_makes_libshumate_s_own_cache(tmp_path):
    """Neither with the tiles nor without them, nor with an older libshumate: its own cache
    (~/.cache/shumate, made as soon as one of its downloaders is) is never made. In a process
    of its own: GLib keeps the cache folder it found first, maybe before the tests' own."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    code = (
        "import gi\n"
        "gi.require_version('Gtk', '4.0')\n"
        "from gi.repository import Gtk\n"
        "Gtk.init()\n"
        "from openexpress.gui import activity_map\n"
        "track = activity_map.Track((0, 1), ((51.5, -0.16), (51.501, -0.161)))\n"
        "for older in (False, True):\n"
        "    if older:\n"
        "        activity_map.can_ask = lambda: False\n"
        "    for tiles in (False, True):\n"
        "        activity_map.set_tiles(tiles)\n"
        "        activity_map.ActivityMap(track)\n")
    env = {**os.environ, "XDG_CACHE_HOME": str(tmp_path / "cache"),
           "XDG_CONFIG_HOME": str(tmp_path / "config")}
    subprocess.run([sys.executable, "-c", code], env=env, check=True, timeout=60,
                   cwd=Path(__file__).resolve().parent.parent)
    assert not (tmp_path / "cache" / "shumate").exists()


class Monitor:
    """A stand-in for Gio.NetworkMonitor: `available`, and its change told to the map."""

    def __init__(self, available):
        self.available, self.handlers = available, {}

    def get_network_available(self):
        return self.available

    def connect(self, name, handler):
        self.handlers[len(self.handlers) + 1] = handler
        return len(self.handlers)

    def disconnect(self, handler_id):
        del self.handlers[handler_id]

    def change(self, available):
        self.available = available
        for handler in list(self.handlers.values()):
            handler(self, available)


def present(win):
    from gi.repository import GLib

    win.toplevel.set_default_size(1000, 800)
    win.toplevel.present()
    for _ in range(200):
        GLib.MainContext.default().iteration(False)


def test_without_internet_the_map_says_only_tiles_downloaded_before_are_shown(
        monkeypatch, no_tile_server):
    from openexpress.gui import activity_map

    monitor = Monitor(False)
    monkeypatch.setattr(activity_map, "_network_monitor", lambda: monitor)
    activity_map.set_tiles(True)
    win, _the_list = a_window(walk())
    page = open_page(win, read_of(sport=WALKING))
    present(win)
    try:
        offline = ("No internet connection: only the parts of the map downloaded before are "
                   "shown")
        assert offline in labels(page)
        monitor.change(True)
        assert offline not in labels(page)
    finally:
        win.toplevel.destroy()
    assert monitor.handlers == {}  # let go once the map is gone from the screen


def test_the_chart_s_cursor_is_marked_on_the_map():
    """The marker at the record of the cursor; hidden until the cursor is placed."""
    win, _the_list = a_window(walk())
    page = open_page(win, read_of(sport=WALKING))
    shown = map_of(page)
    assert not shown.marker.get_visible()
    chart_of(page).area.place(60)
    assert shown.marker.get_visible()
    point = shown.track.points[shown.track.times.index(60)]
    assert (shown.marker.get_latitude(), shown.marker.get_longitude()) == pytest.approx(point)


def test_the_map_has_a_name_for_a_screen_reader_and_is_released_once_closed(no_tile_server,
                                                                           monkeypatch):
    from gi.repository import Gtk

    from openexpress.gui import activity_map

    # GTK gives no way to read an accessible property back: the call that sets it is watched.
    told = []
    real = activity_map.Shumate.Map.update_property

    def update(widget, properties, values):
        told.append(dict(zip(properties, values, strict=True)))
        return real(widget, properties, values)

    monkeypatch.setattr(activity_map.Shumate.Map, "update_property", update)
    activity_map.set_tiles(True)
    win, _the_list = a_window(walk())
    page = open_page(win, read_of(sport=WALKING))
    shown = map_of(page)
    assert {Gtk.AccessibleProperty.LABEL: "Map of the track"} in told
    gone = []
    shown.weak_ref(lambda: gone.append("map"))
    del shown, page
    closed_and_collected(win)
    assert gone == ["map"]


# --- the look of the map ---------------------------------------------------------------------


def a_map():
    """The map of a straight track, 1.1 km from its start to its finish, in a window on the
    screen."""
    from gi.repository import GLib, Gtk

    from openexpress.gui import activity_map

    track = activity_map.Track((0, 600), ((51.5, -0.16), (51.51, -0.16)))
    shown = activity_map.ActivityMap(track)
    toplevel = Gtk.Window(child=shown, default_width=800)
    toplevel.present()
    for _ in range(100):
        GLib.MainContext.default().iteration(False)
    return shown, toplevel


def rgba(text):
    from gi.repository import Gdk

    color = Gdk.RGBA()
    color.parse(text)
    return color


def test_the_track_is_thick_in_its_own_colour_with_a_dark_edge():
    """Orange-red, apart from the water, the green and the streets of the tiles, whatever the
    accent colour of the desktop: 4 pixels of colour and 1.5 of a dark edge on each side."""
    shown, toplevel = a_map()
    try:
        from openexpress.gui import activity_map as am

        path = shown.path
        assert path.track_colour.equal(rgba(am.TRACK_COLOUR)) and path.edge.equal(
            rgba(am.TRACK_EDGE))
        assert (path.width, path.edge_width) == (am.TRACK_WIDTH, am.EDGE_WIDTH)
    finally:
        toplevel.destroy()


def layer_of(marker):
    return marker.get_parent()


def order_of(widget) -> int:
    parent, i = widget.get_parent(), 0
    child = parent.get_first_child()
    while child is not widget:
        child, i = child.get_next_sibling(), i + 1
    return i


def ends_of(shown) -> list:
    """The markers of the start and the finish of a map: all its markers but its cursor."""
    from openexpress.gui.activity_map import Shumate

    return [w for w in descendants(shown.map)
            if isinstance(w, Shumate.Marker) and w is not shown.marker]


def wheel_of(shown):
    """The map's own controller of the mouse wheel, which goes before libshumate's."""
    from gi.repository import Gtk

    controllers = shown.map.observe_controllers()
    return next(c for c in (controllers.get_item(i) for i in range(controllers.get_n_items()))
                if isinstance(c, Gtk.EventControllerScroll)
                and c.get_propagation_phase() == Gtk.PropagationPhase.CAPTURE)


def row_texts(row) -> list[str]:
    """The texts of a row of a section, in their order."""
    from gi.repository import Gtk

    return [w.get_label() for w in descendants(row) if isinstance(w, Gtk.Label)]


def bar_of(row, kind):
    return next((w for w in descendants(row) if isinstance(w, kind)), None)


def test_the_start_and_the_finish_are_marked_and_the_cursor_above_them():
    shown, toplevel = a_map()
    try:
        start, finish = sorted(ends_of(shown), key=lambda m: m.get_latitude())
        assert (start.get_latitude(), start.get_longitude()) == pytest.approx((51.5, -0.16))
        assert (finish.get_latitude(), finish.get_longitude()) == pytest.approx((51.51, -0.16))
        assert start.get_visible() and finish.get_visible()
        from openexpress.gui.activity_map import CURSOR_SIZE, END_SIZE

        assert shown.marker.get_child().get_content_width() == CURSOR_SIZE
        assert [m.get_child().get_content_width() for m in (start, finish)] == [END_SIZE] * 2
        assert END_SIZE < CURSOR_SIZE  # the cursor's is larger
        assert order_of(layer_of(shown.marker)) > order_of(layer_of(start)) > order_of(shown.path)
    finally:
        toplevel.destroy()


def test_a_loop_has_one_marker_for_its_start_and_finish():
    """The walk of the page: its finish a few metres from its start."""
    win, _the_list = a_window(walk())
    page = open_page(win, read_of(sport=WALKING))
    shown = map_of(page)
    from openexpress.gui.activity_map import BOTH_SIZE

    (marker,) = ends_of(shown)
    assert marker.get_child().get_content_width() == BOTH_SIZE
    assert (marker.get_latitude(), marker.get_longitude()) == pytest.approx(shown.track.points[0])


def plain_png(rgba_value=0xFFFFFFFF) -> bytes:
    """A made-up tile of one colour (by default white)."""
    from gi.repository import GdkPixbuf

    pixbuf = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 256, 256)
    pixbuf.fill(rgba_value)
    _ok, data = pixbuf.save_to_bufferv("png", [], [])
    return bytes(data)


def red_of(widget, scale):
    """The widget drawn on black as on a screen of this scale (the desktop's fractional
    scale): the red of each of its pixels, by rows, away from its outer edge."""
    from gi.repository import Gdk, Graphene, Gtk

    width, height = widget.get_width(), widget.get_height()
    snapshot = Gtk.Snapshot()
    snapshot.scale(scale, scale)
    snapshot.append_color(rgba("black"), Graphene.Rect().init(0, 0, width, height))
    Gtk.WidgetPaintable.new(widget).snapshot(snapshot, width, height)
    w, h = int(width * scale), int(height * scale)
    texture = widget.get_native().get_renderer().render_texture(
        snapshot.to_node(), Graphene.Rect().init(0, 0, w, h))
    downloader = Gdk.TextureDownloader.new(texture)
    downloader.set_format(Gdk.MemoryFormat.R8G8B8A8)
    data, stride = downloader.download_bytes()
    data = data.get_data()
    return [data[y * stride + 8:y * stride + (w - 2) * 4:4] for y in range(2, h - 2)]


def only_tiles(shown) -> None:
    """The track and every marker hidden: only the tiles drawn."""
    from gi.repository import Shumate

    from openexpress.gui.activity_map import TrackLayer

    for layer in descendants(shown.map):
        if isinstance(layer, (TrackLayer, Shumate.PathLayer, Shumate.MarkerLayer)):
            layer.set_visible(False)


def until(condition, seconds=5):
    import time

    from gi.repository import GLib

    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        GLib.MainContext.default().iteration(False)


def turn(seconds: float) -> None:
    """The main loop turned for this long (frames drawn, timers run)."""
    until(lambda: False, seconds)


@pytest.mark.parametrize("scale", [1.25, 1.5])
def test_the_tiles_meet_without_a_seam_at_a_fractional_scale(monkeypatch, scale):
    """White tiles on a black background, the track and its markers hidden: where two tiles
    meet between two pixels of the screen, no pixel darker than the tiles (the background
    showing through)."""
    from openexpress.gui import activity_map

    png = plain_png()
    monkeypatch.setattr(activity_map, "_fetch",
                        lambda url, etag: activity_map.Fetched(200, png, '"t"', 3600))
    activity_map.set_tiles(True)
    shown, toplevel = a_map()
    try:
        only_tiles(shown)
        # until the tiles cover the view
        until(lambda: sorted(r for row in red_of(shown.map, 1) for r in row)[100] == 255)
        darkest = min(min(row) for row in red_of(shown.map, scale))
        assert darkest == 255
    finally:
        toplevel.destroy()


def pending(monkeypatch):
    """Tiles asked of the server never answered: (url, cancellable, done) of each."""
    from openexpress.gui import activity_map

    asked = []
    monkeypatch.setattr(activity_map, "_download_later",
                        lambda url, etag, cancellable, done: asked.append((url, cancellable,
                                                                           done)))
    return asked


def test_only_the_tiles_in_view_are_asked_and_those_gone_from_it_let_go(monkeypatch):
    from openexpress.gui import activity_map

    asked = pending(monkeypatch)
    activity_map.set_tiles(True)
    shown, toplevel = a_map()
    try:
        until(lambda: asked, 2)
        turn(0.3)
        width, height = shown.map.get_width(), shown.map.get_height()
        viewport = shown.map.get_viewport()
        view = {activity_map.TILE_URL.format(z=z, x=x, y=y) for z, x, y in (
            p.key for p in activity_map.tile_places(viewport.get_zoom_level(),
                                                    viewport.get_latitude(),
                                                    viewport.get_longitude(), width, height))}
        assert {url for url, _c, _d in asked} == view
        shown.map.center_on(-33.86, 151.21)  # far away
        until(lambda: len(asked) > len(view), 2)
        before = [c for url, c, _d in asked if url in view]
        assert before and all(c.is_cancelled() for c in before)
    finally:
        toplevel.destroy()


def test_a_tile_that_failed_is_asked_again_once_the_network_is_back(monkeypatch):
    from openexpress.gui import activity_map

    monitor = Monitor(False)
    monkeypatch.setattr(activity_map, "_network_monitor", lambda: monitor)
    asked = pending(monkeypatch)
    activity_map.set_tiles(True)
    shown, toplevel = a_map()
    try:
        until(lambda: asked, 2)
        first = [url for url, _c, _d in asked]
        for _url, _c, done in list(asked):
            done(activity_map.Fetched(None, None, None, 0))  # not reached
        turn(0.3)
        assert len(asked) == len(first)  # not asked again while offline
        monitor.change(True)
        until(lambda: len(asked) >= 2 * len(first), 2)
        assert sorted(url for url, _c, _d in asked[len(first):]) == sorted(first)
    finally:
        toplevel.destroy()


def test_while_a_tile_loads_the_one_of_the_zoom_below_is_shown(monkeypatch):
    """The tiles of the view never answered; those of the zoom below already drawn once."""
    from gi.repository import Gdk, GLib

    from openexpress.gui import activity_map

    pending(monkeypatch)
    activity_map.set_tiles(True)
    shown, toplevel = a_map()
    try:
        only_tiles(shown)
        red = Gdk.Texture.new_from_bytes(GLib.Bytes.new(plain_png(0xFF0000FF)))
        viewport = shown.map.get_viewport()
        for place in activity_map.tile_places(viewport.get_zoom_level(),
                                              viewport.get_latitude(), viewport.get_longitude(),
                                              shown.map.get_width(), shown.map.get_height()):
            zoom, x, y = place.key
            shown.tiles.textures[(zoom - 1, x // 2, y // 2)] = red
        shown.tiles.queue_draw()

        def darkest():
            return min(min(row) for row in red_of(shown.map, 1))

        until(lambda: darkest() == 255, 2)  # drawn anew once the window's loop turns
        assert darkest() == 255
    finally:
        toplevel.destroy()


def white_tiles(monkeypatch) -> None:
    from openexpress.gui import activity_map

    png = plain_png()
    monkeypatch.setattr(activity_map, "_fetch",
                        lambda url, etag: activity_map.Fetched(200, png, '"t"', 3600))


def no_more_tiles(monkeypatch) -> None:
    """From now on no tile comes, neither from the server nor from the cache."""
    from openexpress.gui import activity_map

    pending(monkeypatch)
    monkeypatch.setattr(activity_map.TileSource, "do_start_request", never_answered)


def uncovered(widget, share=1.0) -> int:
    """The darkest red of the middle `share` of the widget drawn on black (255: tiles
    everywhere there)."""
    rows = red_of(widget, 1)
    height, width = len(rows), len(rows[0])
    top, left = round(height * (1 - share) / 2), round(width * (1 - share) / 2)
    return min(min(row[left:width - left]) for row in rows[top:height - top])


@pytest.mark.parametrize("steps", [
    (0.2, 0.4, 0.6, 0.8, 1.0, 1.2),  # in, a notch of the mouse wheel at a time
    (-0.2, -0.4, -0.8, -1.0, -1.2),  # out
    (1.0,), (-1.0,), (-2.0,)])
def test_while_the_zoom_changes_the_map_is_never_empty(monkeypatch, steps):
    """The tiles of one zoom drawn, then no tile comes any more: at each step of the zoom,
    everywhere the map showed before has a tile (those drawn, scaled: of the zoom below or
    above), never the background. Zoomed out, the view's new edges are not checked: no tile
    there was drawn yet."""
    from openexpress.gui import activity_map

    white_tiles(monkeypatch)
    activity_map.set_tiles(True)
    shown, toplevel = a_map()
    try:
        only_tiles(shown)
        viewport = shown.map.get_viewport()
        start = viewport.get_zoom_level()  # the zoom the page opens with, alone drawn
        until(lambda: uncovered(shown.map) == 255)
        assert uncovered(shown.map) == 255  # the first zoom drawn whole
        no_more_tiles(monkeypatch)
        for step in steps:
            viewport.set_zoom_level(start + step)
            turn(0.05)  # a few frames
            shown_before = min(1.0, 2 ** step)  # the middle of the view, zoomed out
            assert uncovered(shown.map, shown_before) == 255, f"empty at {step:+} zoom"
    finally:
        toplevel.destroy()


def test_the_tiles_of_the_zoom_before_are_let_go_once_the_new_ones_are_drawn(monkeypatch):
    from openexpress.gui import activity_map

    white_tiles(monkeypatch)
    activity_map.set_tiles(True)
    shown, toplevel = a_map()
    try:
        only_tiles(shown)  # the track drawn over white tiles would never let the map be white
        viewport = shown.map.get_viewport()
        zoom = round(viewport.get_zoom_level())
        until(lambda: uncovered(shown.map) == 255)
        assert uncovered(shown.map) == 255  # the first zoom drawn whole
        viewport.set_zoom_level(zoom + 1)
        until(lambda: uncovered(shown.map) == 255 and not shown.tiles.asked)
        assert uncovered(shown.map) == 255 and not shown.tiles.asked
        turn(0.1)
        assert {key[0] for key in shown.tiles.textures} == {zoom + 1}
    finally:
        toplevel.destroy()


def never_answered(self, x, y, zoom, cancellable):
    """A tile source whose tiles never come (not even from its cache)."""
    from gi.repository import Shumate

    return Shumate.DataSourceRequest.new(x, y, zoom)


# --- the laps --------------------------------------------------------------------------------


def lapped_walk(device_laps=True, metres=3250):
    """A walk of `metres` around a loop, a record each 2 s at 1.25 m/s; the device's laps of
    1 km (the last one shorter), or one lap of the whole of it."""
    import math

    from openexpress import fit

    begin = START + FIT_EPOCH
    samples, distance, t = [], 0.0, 0
    while distance < metres:
        distance = min(metres, distance + 2.5)
        angle = 2 * math.pi * distance / metres
        samples.append(fit.Sample(begin + t, distance=distance, speed=1.25,
                                  heart_rate=100 + int(distance // 1000) * 5,
                                  altitude=100 + 5 * math.sin(angle),
                                  latitude=51.5 + 0.004 * math.sin(angle),
                                  longitude=-0.16 + 0.008 * math.cos(angle)))
        t += 2
    laps, first = [], 0
    for i, sample in enumerate(samples):
        if sample.distance >= (len(laps) + 1) * 1000 or i == len(samples) - 1:
            time = sample.time - samples[first].time
            laps.append(fit.Lap(samples[first].time, float(time), float(time),
                                sample.distance - len(laps) * 1000, 1.25, 100 + len(laps) * 5,
                                110 + len(laps) * 5))
            first = i
    if not device_laps:
        laps = [fit.Lap(begin, float(t), float(t), metres)]
    return fit.ActivityData(fit.FileState.WHOLE, start=begin, sport=WALKING,
                            timer_time=float(t), elapsed_time=float(t), distance=metres,
                            ascent=10, avg_speed=1.25, avg_heart_rate=105, max_heart_rate=120,
                            samples=tuple(samples), laps=tuple(laps))


def page_of(monkeypatch, data, sport=WALKING):
    """The page of an activity whose file holds `data` (fit.ActivityData)."""
    from openexpress.gui import activity_page

    monkeypatch.setattr(activity_page, "_data", lambda found, activity: data)
    win, _the_list = a_window(b"")
    return win, open_page(win, read_of(sport=sport))


def lap_list(page):
    from openexpress.gui.activity_laps import LapList

    found = [w for w in descendants(page) if isinstance(w, LapList)]
    return found[0] if found else None


def lap_rows(page):
    from gi.repository import Adw

    return [w for w in descendants(lap_list(page)) if isinstance(w, Adw.ActionRow)]


def test_the_laps_are_rows_under_the_chart(monkeypatch):
    """Each lap of the device a row, its line as the words say it; under the chart."""
    from openexpress.gui.words import lap_caption

    data = lapped_walk()
    _win, page = page_of(monkeypatch, data)
    laps = lap_list(page)
    assert laps is not None and "Laps" in labels(page)
    rows = lap_rows(page)
    assert [r.get_title() for r in rows] == ["Lap 1", "Lap 2", "Lap 3", "Lap 4"]
    assert [r.get_subtitle() for r in rows] == [lap_caption(lap, WALKING) for lap in data.laps]
    assert order_of(laps) > order_of(chart_of(page))


def chosen_rows(page) -> list[int]:
    return [i for i, row in enumerate(lap_rows(page)) if row.has_css_class("oe-lap-chosen")]


def test_a_lap_chosen_is_shown_on_the_chart_and_the_map_and_chosen_again_it_is_not(monkeypatch):
    from openexpress.gui.activity_laps import lap_span

    data = lapped_walk()
    _win, page = page_of(monkeypatch, data)
    chart, shown = chart_of(page), map_of(page)
    origin = data.samples[0].time
    rows = lap_rows(page)
    assert chart.area.lap is None and shown.path.chosen is None and chosen_rows(page) == []
    rows[1].emit("activated")
    span = lap_span(data.laps[1], origin)
    assert chart.area.lap == span and shown.path.chosen == span and chosen_rows(page) == [1]
    rows[2].emit("activated")  # another: moved
    assert chart.area.lap == lap_span(data.laps[2], origin) and chosen_rows(page) == [2]
    rows[2].emit("activated")  # again: taken off
    assert chart.area.lap is None and shown.path.chosen is None and chosen_rows(page) == []


def test_a_lap_is_chosen_with_the_keyboard(monkeypatch):
    """A row takes the focus; Enter or Space activates it as a click."""
    _win, page = page_of(monkeypatch, lapped_walk())
    row = lap_rows(page)[0]
    assert row.get_activatable() and row.get_focusable()
    row.activate()
    assert chosen_rows(page) == [0]


def test_kilometres_in_place_of_laps_where_the_device_kept_none(monkeypatch):
    _win, page = page_of(monkeypatch, lapped_walk(device_laps=False))
    assert "Kilometres" in labels(page) and "Laps" not in labels(page)
    assert [r.get_title() for r in lap_rows(page)] == [
        "Kilometre 1", "Kilometre 2", "Kilometre 3", "Kilometre 4"]


@pytest.mark.parametrize("data", ["short", "workout"])
def test_no_laps_for_a_short_activity_without_laps_or_a_workout(monkeypatch, data):
    _win, page = page_of(monkeypatch, lapped_walk(device_laps=False, metres=1500)
                         if data == "short" else fit_of(heart_only()))
    assert lap_list(page) is None
    assert "Laps" not in labels(page) and "Kilometres" not in labels(page)


def fit_of(data: bytes):
    from openexpress import fit

    return fit.activity_data(data)


def test_the_chosen_lap_is_a_band_behind_the_chart(monkeypatch):
    """A column of the chart within the lap's time is tinted, one outside is not."""
    from openexpress.gui import activity_chart

    data = lapped_walk()
    win, page = page_of(monkeypatch, data)
    present(win)
    try:
        chart = chart_of(page)
        lap_rows(page)[1].emit("activated")
        turn(0.2)
        area = chart.area
        plot = activity_chart._plot(area, area.get_width(), area.get_height())
        start, end = area.lap
        pixels = colours_of(area, "white")
        rows = range(round(plot.top) + 2, round(plot.bottom) - 2)

        def median_red(at):
            x = round(plot.x(at))
            return sorted(pixels[y][x][0] for y in rows)[len(rows) // 2]

        assert median_red((start + end) / 2) < 245
        assert median_red(start / 2) == 255
    finally:
        win.toplevel.destroy()


def test_the_track_is_drawn_where_the_map_places_it_and_a_chosen_lap_stands_out(monkeypatch):
    """The track's colour at the place of a record, as libshumate places it; a lap chosen at
    full strength, the rest of the track half as strong. Its colours off: one colour."""
    from openexpress.gui import activity_colours

    activity_colours.set_colours(False)
    data = lapped_walk()
    win, page = page_of(monkeypatch, data)
    present(win)
    try:
        shown = map_of(page)
        for marker in ends_of(shown):
            marker.set_visible(False)
        viewport = shown.map.get_viewport()

        def red_at(sample):
            x, y = viewport.location_to_widget_coords(shown.map, sample.latitude,
                                                      sample.longitude)
            return colours_of(shown.map)[round(y)][round(x)][0]

        in_first, in_second = data.samples[200], data.samples[600]  # in laps 1 and 2
        until(lambda: red_at(in_first) > 200)
        assert red_at(in_first) == pytest.approx(0xe5, abs=12)
        assert red_at(in_second) == pytest.approx(0xe5, abs=12)
        lap_rows(page)[1].emit("activated")
        until(lambda: 60 < red_at(in_first) < 170)  # drawn anew once the window's loop turns
        assert 60 < red_at(in_first) < 170  # faded
        assert red_at(in_second) == pytest.approx(0xe5, abs=12)
    finally:
        win.toplevel.destroy()


def rgb_of(hex_colour: str) -> tuple[int, int, int]:
    return tuple(int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))


def test_the_track_coloured_by_its_first_series_with_its_legend(monkeypatch):
    """By heart rate when the page opens (the first series of its records): the ends of the scale
    the activity's 5th and 95th percentile, said under the map with their unit; Pace under the
    map, the track and the legend follow it."""
    from openexpress.gui import activity_colours

    win, page = page_of(monkeypatch, lapped_walk())  # 100 bpm the first km, 115 the last
    shown = map_of(page)
    legend = shown.legend
    assert legend.get_parent() is shown and order_of(legend) < order_of(shown.note)
    assert legend.get_visible() and legend.switch.get_active()
    assert legend.name.get_label() == "Track colour: heart rate"
    assert (legend.low.get_label(), legend.high.get_label()) == ("100 bpm", "115 bpm")
    colours = shown.path.colours
    assert len(colours) == len(shown.path.times)
    assert colours[0] == activity_colours.SCALE[0] and colours[-1] == activity_colours.SCALE[-1]
    assert shown.path.edge.to_string() == rgba(activity_colours.EDGE).to_string()
    map_buttons(page)[2].emit("clicked")  # Pace
    assert legend.name.get_label() == "Track colour: pace"
    assert legend.low.get_label().endswith(" /km") and legend.high.get_label().endswith(" /km")
    assert shown.path.colours != colours


def test_the_track_s_colours_turned_off_are_kept_for_the_next_page(monkeypatch):
    """Off: the track in its one colour on its own edge, the legend but its switch hidden; so
    on the next page too, until turned on."""
    from openexpress.gui import activity_colours, activity_map
    from openexpress.gui.gui_settings import load_gui_settings

    _win, page = page_of(monkeypatch, lapped_walk())
    shown = map_of(page)
    shown.legend.switch.set_active(False)
    assert shown.path.colours is None
    assert shown.path.edge.to_string() == rgba(activity_map.TRACK_EDGE).to_string()
    assert not shown.legend.scale.get_visible() and shown.legend.switch.get_visible()
    assert load_gui_settings()[activity_colours.SETTING] is False
    _win, page = page_of(monkeypatch, lapped_walk())
    again = map_of(page)
    assert again.path.colours is None and not again.legend.switch.get_active()
    again.legend.switch.set_active(True)
    assert again.path.colours is not None and again.legend.scale.get_visible()


def test_the_coloured_track_on_the_map_and_a_chosen_lap_over_its_colours(monkeypatch):
    """Each place in the colour of its record; a lap chosen at full strength, the rest of the
    track half as strong in its colours."""
    from openexpress.gui import activity_colours

    data = lapped_walk()
    win, page = page_of(monkeypatch, data)
    present(win)
    try:
        shown = map_of(page)
        for marker in ends_of(shown):
            marker.set_visible(False)
        viewport = shown.map.get_viewport()

        def colour_at(sample):
            x, y = viewport.location_to_widget_coords(shown.map, sample.latitude,
                                                      sample.longitude)
            return colours_of(shown.map)[round(y)][round(x)]

        in_first, in_last = data.samples[200], data.samples[-50]  # 100 and 115 bpm
        low, high = (rgb_of(activity_colours.SCALE[i]) for i in (0, -1))
        until(lambda: colour_at(in_first)[2] > 150)
        assert colour_at(in_first) == pytest.approx(low, abs=12)
        assert colour_at(in_last) == pytest.approx(high, abs=12)
        lap_rows(page)[3].emit("activated")
        until(lambda: 60 < colour_at(in_first)[2] < 170)  # drawn anew once the loop turns
        assert 60 < colour_at(in_first)[2] < 170  # faded, still blue
        assert colour_at(in_last) == pytest.approx(high, abs=12)
    finally:
        win.toplevel.destroy()


def scrolled_of(widget):
    """The scrolled window of the page around the widget (a status page has one too)."""
    from gi.repository import Gtk

    return widget.get_ancestor(Gtk.ScrolledWindow)


@pytest.mark.parametrize("ctrl", [False, True])
def test_the_mouse_wheel_over_the_map_scrolls_the_page_ctrl_with_it_zooms(monkeypatch, ctrl):
    """Without Ctrl the page scrolls and the map says how to zoom it; with Ctrl the map
    (libshumate) takes the wheel and the page stays."""
    from openexpress.gui import activity_map

    monkeypatch.setattr(activity_map, "_with_ctrl", lambda controller: ctrl)
    win, page = page_of(monkeypatch, lapped_walk())
    present(win)
    try:
        shown = map_of(page)
        page_scroll = scrolled_of(shown).get_vadjustment()
        zoom = shown.map.get_viewport().get_zoom_level()
        assert page_scroll.get_upper() > page_scroll.get_page_size()  # the page scrolls
        taken = wheel_of(shown).emit("scroll", 0.0, 1.0)
        assert taken is not ctrl
        assert (page_scroll.get_value() > 0) is not ctrl
        assert shown.map.get_viewport().get_zoom_level() == zoom
        assert shown.hint.get_visible() is not ctrl
        if not ctrl:
            assert shown.hint.get_label() == "Ctrl + scroll to zoom"
    finally:
        win.toplevel.destroy()


def test_the_hint_of_ctrl_goes_away(monkeypatch):
    from openexpress.gui import activity_map

    monkeypatch.setattr(activity_map, "_with_ctrl", lambda controller: False)
    monkeypatch.setattr(activity_map, "HINT_S", 0.05)
    win, page = page_of(monkeypatch, lapped_walk())
    present(win)
    try:
        shown = map_of(page)
        wheel_of(shown).emit("scroll", 0.0, 1.0)
        assert shown.hint.get_visible()
        until(lambda: not shown.hint.get_visible(), 2)
        assert not shown.hint.get_visible()
    finally:
        win.toplevel.destroy()


def test_the_buttons_of_the_map_zoom_it_by_a_whole_level():
    from gi.repository import Gtk

    shown, toplevel = a_map()
    try:
        viewport = shown.map.get_viewport()
        buttons = [w for w in descendants(shown) if isinstance(w, Gtk.Button)
                   and w.get_tooltip_text() in ("Zoom In", "Zoom Out")]
        zoom_in, zoom_out = sorted(buttons, key=lambda b: b.get_tooltip_text() != "Zoom In")
        viewport.set_zoom_level(14.4)
        zoom = 14
        zoom_in.emit("clicked")
        until(lambda: viewport.get_zoom_level() == pytest.approx(zoom + 1), 2)
        assert viewport.get_zoom_level() == pytest.approx(zoom + 1)  # to the next whole level
        zoom_out.emit("clicked")
        until(lambda: viewport.get_zoom_level() == pytest.approx(zoom), 2)
        assert viewport.get_zoom_level() == pytest.approx(zoom)
    finally:
        toplevel.destroy()


# --- the look --------------------------------------------------------------------------------


def sport_dot(page):
    from gi.repository import Gtk

    found = [w for w in descendants(page) if isinstance(w, Gtk.Widget) and w.has_css_class("oe-sport-dot")]
    return found[0] if found else None


def test_a_dot_of_the_sport_s_colour_before_the_title_not_in_a_narrow_window(monkeypatch):
    """A walk: green, from the program's style, before the title of its heading; in a narrow
    window not shown (the title has the whole width)."""
    from openexpress.gui.activity_overview import Heading

    program_style()
    win, page = page_of(monkeypatch, lapped_walk())
    present(win)
    try:
        dot = sport_dot(page)
        assert dot is not None and dot.has_css_class("oe-sport-foot") and dot.get_mapped()
        assert dot.get_ancestor(Heading) is not None
        turn(0.1)
        pixels = colours_of(dot)
        middle = pixels[len(pixels) // 2][len(pixels[0]) // 2]
        assert middle == pytest.approx((0x26, 0xa2, 0x69), abs=3)
        win.toplevel.set_default_size(360, 800)
        until(lambda: not dot.get_visible(), 2)
        assert not dot.get_visible()
    finally:
        win.toplevel.destroy()


# --- heart rate zones ------------------------------------------------------------------------

ZONE_BOUNDS = (120, 140, 155, 165, 178, 190)  # made-up


def zoned(data, times=(2190, 300, 0, 0, 0, 0)):
    """The activity with heart rate zones as a device keeps them (made-up)."""
    import dataclasses

    from openexpress import fit

    return dataclasses.replace(data, zones=fit.HeartRateZones(
        times=times, bounds=ZONE_BOUNDS, method="threshold", max_heart_rate=190,
        threshold_heart_rate=165))


def zone_section(page):
    from openexpress.gui.activity_zones import ZoneList

    found = [w for w in descendants(page) if isinstance(w, ZoneList)]
    return found[0] if found else None


def test_the_heart_rate_zones_over_the_chart(monkeypatch):
    """Under the bar of their shares, zone 5 on top, then 4 to 1 and below zone 1: each with
    its bounds, its time and share, and a bar of its share in the zone's colour; under the
    title how the device worked out the bounds."""
    from openexpress.gui.activity_zones import ZONE_COLOURS

    _win, page = page_of(monkeypatch, zoned(lapped_walk()))
    shown = zone_section(page)
    assert shown is not None and order_of(shown) < order_of(chart_of(page))
    texts = labels(page)
    assert "Heart Rate Zones" in texts
    assert "Bounds from the device: % of lactate threshold (165 bpm)" in texts
    from openexpress.gui.activity_zones import ZoneBar

    texts = [row_texts(r) for r in shown.rows]
    assert [name for name, _span, _share in texts] == [
        "Zone 5", "Zone 4", "Zone 3", "Zone 2", "Zone 1", "Below Zone 1"]
    assert [span for _name, span, _share in texts] == [
        "above 177 bpm", "165–177 bpm", "155–164 bpm", "140–154 bpm", "120–139 bpm",
        "below 120 bpm"]
    assert texts[4][2] == "5:00 · 12%" and texts[5][2] == "36:30 · 88%"
    bars = [bar_of(r, ZoneBar) for r in shown.rows]
    assert [round(b.share, 2) for b in bars] == [0, 0, 0, 0, 0.12, 0.88]
    assert [b.colour for b in bars] == list(reversed(ZONE_COLOURS))


def test_each_zone_s_colour_reads_on_the_cards_of_both_styles():
    """A contrast of 3:1 and a margin (a twentieth) with the light card and the dark one, as a
    bar needs."""
    from openexpress.gui.activity_zones import ZONE_COLOURS

    cards = {"light": "#ffffff", "dark": "#343437"}  # the dark: white at 8 % over #222226
    weakest = min(contrast(colour, card) for colour in ZONE_COLOURS for card in cards.values())
    assert weakest >= NON_TEXT_CONTRAST_WITH_MARGIN


def test_no_zones_without_them_in_the_file(monkeypatch):
    _win, page = page_of(monkeypatch, lapped_walk())
    assert zone_section(page).rows == [] and "Heart Rate Zones" not in labels(page)


def with_effect(data, aerobic=1.6, anaerobic=0.0, load=28.4):
    """The activity with its training effect and load as a device keeps them (made-up)."""
    import dataclasses

    return dataclasses.replace(data, aerobic_effect=aerobic, anaerobic_effect=anaerobic,
                               training_load=load)


def effect_section(page):
    from openexpress.gui.activity_effect import EffectList

    found = [w for w in descendants(page) if isinstance(w, EffectList)]
    return found[0] if found else None


def test_the_training_effect_under_the_laps(monkeypatch):
    """Aerobic and anaerobic, each its value with its word and a bar over 0-5 in the accent
    colour; the training load as a whole number, no bar."""
    from openexpress.gui.activity_colours import accent_colour

    _win, page = page_of(monkeypatch, with_effect(zoned(lapped_walk()), aerobic=2.4,
                                                  anaerobic=1.2))
    shown = effect_section(page)
    assert shown is not None and order_of(shown) > order_of(lap_list(page))
    assert "Training Effect" in labels(page)
    from openexpress.gui.activity_effect import EffectBar

    assert [row_texts(r) for r in shown.rows] == [
        ["Aerobic", "2.4\u00a0· Maintaining"], ["Anaerobic", "1.2\u00a0· Minor benefit"],
        ["Training Load", "28"]]
    bars = [bar_of(r, EffectBar) for r in shown.rows]
    assert [round(b.share, 2) for b in bars[:2]] == [0.48, 0.24] and bars[2] is None
    assert bars[0].fill().to_string() == accent_colour().to_string()


def test_a_row_of_the_training_effect_not_in_the_file_is_left_out(monkeypatch):
    _win, page = page_of(monkeypatch, with_effect(lapped_walk(), aerobic=None, load=None))
    assert [row_texts(r)[0] for r in effect_section(page).rows] == ["Anaerobic"]


def test_no_training_effect_without_it_in_the_file(monkeypatch):
    _win, page = page_of(monkeypatch, zoned(lapped_walk()))
    assert effect_section(page) is None and "Training Effect" not in labels(page)


def plateaus():
    """Ten minutes of heart rate: 110 bpm, then 150 bpm (made-up), a record a second."""
    from openexpress import fit

    begin = START + FIT_EPOCH
    samples = tuple(fit.Sample(begin + s, heart_rate=110 if s < 300 else 150) for s in range(600))
    return fit.ActivityData(fit.FileState.WHOLE, start=begin, sport=TRAINING, timer_time=600.0,
                            avg_heart_rate=130, max_heart_rate=150, calories=80,
                            samples=samples)


def test_the_bands_of_the_zones_behind_the_chart_of_heart_rate(monkeypatch):
    """Faint, in the zones' colours, for zones 1 to 5 only: none below zone 1."""
    from openexpress.gui import activity_chart

    win, page = page_of(monkeypatch, zoned(plateaus()), sport=TRAINING)
    present(win)
    try:
        area = chart_of(page).area
        assert area.zones == ZONE_BOUNDS
        turn(0.2)
        plot = activity_chart._plot(area, area.get_width(), area.get_height())
        pixels = colours_of(area, "white")
        x = round(plot.x(150))  # the line at 110 bpm there
        zone1, zone2, below = (pixels[round(plot.y(v))][x] for v in (130, 147, 115))
        assert zone1[2] > zone1[0] + 8  # blue
        assert zone2[1] > zone2[0] + 8  # green
        assert below == (255, 255, 255)
    finally:
        win.toplevel.destroy()


def a_walk_below_zone_1():
    """Ten minutes of a slow walk (made-up): its heart rate from 95 up to 124 bpm, only its
    last minutes in zone 1 (ZONE_BOUNDS)."""
    from openexpress import fit

    begin = START + FIT_EPOCH
    samples = tuple(fit.Sample(begin + s, heart_rate=95 + s * 30 // 600) for s in range(600))
    return fit.ActivityData(fit.FileState.WHOLE, start=begin, sport=TRAINING, timer_time=600.0,
                            avg_heart_rate=110, max_heart_rate=124, calories=40,
                            samples=samples)


def waves(sport, more=None, distance=None):
    """An hour of `sport` (made-up), a record every 5 s: its heart rate in three waves from 128 to
    168 bpm, beginning and ending at 148, through zones 1 to 4 (ZONE_BOUNDS); `more`: what else
    each record holds at its second."""
    import math

    from openexpress import fit

    begin = START + FIT_EPOCH
    samples = tuple(fit.Sample(begin + s, heart_rate=round(148 + 20 * math.sin(
        6 * math.pi * s / 3600)), **(more(s) if more else {})) for s in range(0, 3600, 5))
    return fit.ActivityData(fit.FileState.WHOLE, start=begin, sport=sport, timer_time=3600.0,
                            avg_heart_rate=148, max_heart_rate=168, calories=600,
                            samples=samples, distance=distance)


def a_run_in_waves():
    """An hour of heart rate in waves alone (the chart has only that series)."""
    return waves(TRAINING)


def a_hike_in_waves():
    """The same hour as a hike, with its distance and its elevation (the chart's switch: heart
    rate, elevation, pace)."""
    import math

    def of_the_hike(s):
        return {"distance": s * 3.0, "speed": 3.0,
                "altitude": 100 + 40 * math.sin(math.pi * s / 3600)}

    return waves(HIKING, of_the_hike, distance=10_800.0)


def hex_of(pixel) -> str:
    return "#" + "".join(f"{c:02x}" for c in pixel)


@contextlib.contextmanager
def zone_chart(monkeypatch, data, language="en", dark=False):
    """The page of `data`, an activity with heart rate, in `language` and a style: its chart and
    the window's background; the language and the style put back after."""
    from gi.repository import Adw

    from openexpress import i18n

    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT)
    i18n.setup(language)
    try:
        win, page = page_of(monkeypatch, data, sport=TRAINING)
        present(win)
        try:
            turn(0.2)
            yield chart_of(page), "#222226" if dark else "#fafafb"
        finally:
            win.toplevel.destroy()
    finally:
        i18n.setup("en")
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)


def bands_of(area, plot) -> dict:
    """The band of each zone the chart draws, its top and its bottom, by the zone's name."""
    from openexpress.gui import activity_chart, words

    return {words.zone_name(zone): (plot.y(top), plot.y(bottom))
            for zone, bottom, top in activity_chart._bands(area, plot.values)}


def test_a_lone_band_of_a_zone_has_its_name_beside_the_chart(monkeypatch):
    """A slow walk: the one band behind its chart (zone 1, on top) has its name right of the
    plot, after a square, level with the band's middle, the margin as wide as that name needs;
    drawn only, not said: the cursor says its time and value as ever, and no label of the chart
    is a zone's name."""
    from gi.repository import Gtk

    from openexpress.gui import words

    with zone_chart(monkeypatch, zoned(a_walk_below_zone_1(), times=(590, 10, 0, 0, 0, 0))) as (
            chart, background):
        area = chart.area
        marks, plot = zone_marks(monkeypatch, area, background), chart_plot(area)
        bands = bands_of(area, plot)
        assert list(bands) == ["Zone 1"] and list(marks["names"]) == ["Zone 1"]
        assert zone_marks_misplaced(marks, plot, area.get_width()) == []
        _left, top, _right, bottom = marks["names"]["Zone 1"]
        upper, lower = bands["Zone 1"]
        assert abs((top + bottom) / 2 - (upper + lower) / 2) <= 1
        area.place(300)
        said = [area.cursor_text(), chart.value_label.get_label(),
                *(w.get_label() for w in descendants(chart) if isinstance(w, Gtk.Label))]
        assert not any(words.zone_name(zone) in text for text in said for zone in range(1, 6))
        assert area.cursor_text()


def test_every_band_within_the_axis_has_its_name_the_names_moved_apart(monkeypatch):
    """Bands lower than a line of text too (made-up bounds: zone 3 begins 3 bpm under the top
    of the chart): each named, zone 3 on top, two names never touching, none beyond the plot's
    height; zones 4 and 5, above the axis, none."""
    import dataclasses
    import itertools

    data = zoned(plateaus())
    data = dataclasses.replace(data, zones=dataclasses.replace(
        data.zones, bounds=(120, 140, 157, 165, 178, 190)))
    with zone_chart(monkeypatch, data) as (chart, background):
        area = chart.area
        marks, plot = zone_marks(monkeypatch, area, background), chart_plot(area)
        bands, names = bands_of(area, plot), marks["names"]
        heights = {said: lower - upper for said, (upper, lower) in bands.items()}
        assert list(heights) == ["Zone 1", "Zone 2", "Zone 3"]
        assert heights["Zone 3"] < marks["tall"]
        assert sorted(names, key=lambda said: names[said][1]) == ["Zone 3", "Zone 2", "Zone 1"]
        boxes = sorted(names.values(), key=lambda box: box[1])
        assert all(upper[3] < lower[1] for upper, lower in itertools.pairwise(boxes))
        assert zone_marks_misplaced(marks, plot, area.get_width()) == []


def test_the_names_are_beside_the_plot_and_the_times_under_it(monkeypatch):
    """A run in waves through zones 1 to 4: each band named; the bands, the grid and the line
    end where the plot does, before the squares; the times are under the plot, none reaching a
    name or a square, the last within the chart; drawn again, the chart is the same."""
    with zone_chart(monkeypatch, zoned(a_run_in_waves(), times=(0, 600, 1800, 1200, 0, 0))) as (
            chart, background):
        area = chart.area
        marks = zone_marks(monkeypatch, area, background)
        again = zone_marks(monkeypatch, area, background)["pixels"]
        plot, pixels = chart_plot(area), marks["pixels"]
        bands = bands_of(area, plot)
        assert len(bands) >= 4 and sorted(marks["names"]) == sorted(bands)
        assert zone_marks_misplaced(marks, plot, area.get_width()) == []
        boxes = [*marks["names"].values(), *marks["squares"].values()]
        beyond = round(plot.right) + 2
        assert all(left > beyond for left, *_rest in boxes)
        assert {hex_of(pixels[y][beyond]) for y in range(round(plot.top), round(plot.bottom))
                } == {background}
        clock = re.compile(r"\d+:\d\d(:\d\d)?")
        times = [box for said, box in marks["texts"].items()
                 if clock.fullmatch(said) and box[1] > plot.bottom]
        assert len(times) >= 4 and all(
            top >= plot.bottom for _left, top, _right, _bottom in times)
        assert not any(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
                       for a in times for b in boxes)
        assert max(right for _left, _top, right, _bottom in times) <= area.get_width()
        assert again == pixels


@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize("accent", ACCENTS)
def test_the_frame_of_the_focus_of_the_chart_stands_out_in_each_accent_colour(
        monkeypatch, in_the_window, accent, dark):
    """On the page, as drawn, on all four sides, for every accent colour of the desktop and the
    blue of a libadwaita that has none."""
    colour = accent_drawn(accent, dark)
    in_the_window("accent_colour", lambda: colour)
    with zone_chart(monkeypatch, zoned(a_run_in_waves(), times=(0, 600, 1800, 1200, 0, 0)),
                    dark=dark) as (chart, background):
        area = chart.area
        without = colours_of(area, background)
        toplevel = area.get_root()
        toplevel.set_focus_visible(True)
        assert area.grab_focus()
        toplevel.set_focus_visible(True)
        turn(0.2)
        framed = colours_of(area, background)
        width, height = len(framed[0]), len(framed)
        edges = [(x, y) for x in range(width) for y in (0, 1, height - 2, height - 1)]
        edges += [(x, y) for y in range(height) for x in (0, 1, width - 2, width - 1)]
        on_the_page = [(x, y) for x, y in edges if hex_of(without[y][x]) == background]
        assert len(on_the_page) > 0.8 * len(edges)  # but for the words the frame passes over
        found = [contrast(hex_of(framed[y][x]), background) for x, y in on_the_page]
        assert min(found) >= NON_TEXT_CONTRAST, (accent, round(min(found), 2))


@pytest.mark.parametrize("dark", [False, True])
def test_the_square_of_a_name_is_its_zone_s_colour_with_an_edge_seen_in_either_style(
        monkeypatch, dark):
    """Inside each square its zone's colour at full strength (that of the bar of the zones'
    shares), standing out from the window's background as a mark must, so that the zones are
    told apart by it: the squares of two zones next to each other differ. The square's edge
    stands out as much."""
    import itertools

    from openexpress.gui import words
    from openexpress.gui.activity_zones import ZONE_COLOURS

    with zone_chart(monkeypatch, zoned(a_run_in_waves(), times=(0, 600, 1800, 1200, 0, 0)),
                    dark=dark) as (chart, background):
        area = chart.area
        marks = zone_marks(monkeypatch, area, background)
        pixels, bands = marks["pixels"], bands_of(area, chart_plot(area))
        assert len(marks["squares"]) >= 4 and set(marks["squares"]) == set(bands)
        insides = []
        for zone in range(1, 6):
            said = words.zone_name(zone)
            if said not in marks["squares"]:
                continue
            left, top, right, bottom = marks["squares"][said]
            inside = pixels[(top + bottom) // 2][(left + right) // 2]
            assert contrast(hex_of(inside), background) >= NON_TEXT_CONTRAST, said
            assert all(abs(a - int(ZONE_COLOURS[zone][k:k + 2], 16)) <= 1
                       for a, k in zip(inside, (1, 3, 5), strict=True)), said
            edge = pixels[top][(left + right) // 2]
            assert contrast(hex_of(edge), background) >= NON_TEXT_CONTRAST, said
            insides.append(inside)
        # 40 of 255 in one channel at least: far above the ±1 of drawing, just under the closest
        # neighbours of the palette (zones 3 and 4, #bd8100 and #e66100: 41 in red); a palette
        # that brings two neighbouring zones closer than that fails here.
        assert all(max(abs(a - b) for a, b in zip(one, next_one, strict=True)) >= 40
                   for one, next_one in itertools.pairwise(insides))


def test_the_names_of_the_bands_in_polish_and_the_margin_as_they_need(monkeypatch):
    with zone_chart(monkeypatch, zoned(a_walk_below_zone_1(), times=(590, 10, 0, 0, 0, 0)),
                    "pl") as (chart, background):
        area = chart.area
        marks, plot = zone_marks(monkeypatch, area, background), chart_plot(area)
        assert list(marks["names"]) == ["Strefa 1"]
        assert zone_marks_misplaced(marks, plot, area.get_width()) == []


def test_the_margin_is_as_wide_as_the_names_of_the_bands_within_the_axis(monkeypatch,
                                                                          in_the_window):
    """Made-up names, each longer than the one below it: a walk whose axis holds zone 1's band
    alone has room for its name, not for one of a zone above."""
    def zone_name(zone):
        return "Zone " + "W" * 4 * zone

    in_the_window("zone_name", zone_name)
    with zone_chart(monkeypatch, zoned(a_walk_below_zone_1(), times=(590, 10, 0, 0, 0, 0))) as (
            chart, background):
        area = chart.area
        marks, plot = zone_marks(monkeypatch, area, background), chart_plot(area)
        assert list(bands_of(area, plot)) == [zone_name(1)]
        assert zone_name(1) in marks["texts"] and zone_name(2) not in marks["texts"]
        assert zone_marks_misplaced(marks, plot, area.get_width()) == []
        assert plot.right < plot_without_zones(area).right


def test_without_a_band_the_chart_has_its_whole_width(monkeypatch):
    """No room for names where no band is drawn: heart rate without zones in the file, and a
    walk whose axis is under zone 1 (made-up bounds above it)."""
    import dataclasses

    walk = zoned(a_walk_below_zone_1())
    for data in (plateaus(), dataclasses.replace(walk, zones=dataclasses.replace(
            walk.zones, bounds=(150, 160, 170, 180, 190, 200)))):
        with zone_chart(monkeypatch, data) as (chart, background):
            area = chart.area
            marks, plot = zone_marks(monkeypatch, area, background), chart_plot(area)
            assert bands_of(area, plot) == {} and not marks["squares"]
            assert plot.right == plot_without_zones(area).right


def test_heart_rate_pace_and_heart_rate_again_in_one_window(monkeypatch):
    """The names' margin only on heart rate: pace has the whole width (a line of the grid runs on
    there), and heart rate again is drawn as at first, its margin the same."""
    from fakes import plot_without_zones
    from gi.repository import Adw

    from openexpress.gui import activity_chart

    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
    win, page = page_of(monkeypatch, zoned(a_hike_in_waves(), times=(
        0, 600, 1800, 1200, 0, 0)), sport=HIKING)
    present(win)
    try:
        area = chart_of(page).area

        def drawn():
            area.queue_draw()
            turn(0.2)
            return (activity_chart._plot(area, area.get_width(), area.get_height()),
                    plot_without_zones(area), colours_of(area, "white"))

        buttons = switch_of(page)
        assert [b.get_label() for b in buttons] == ["Heart rate", "Pace"]
        first, whole, pixels = drawn()
        assert first.right < whole.right
        for button in buttons[1:]:
            button.set_active(True)
            plot, whole, other = drawn()
            assert plot.right == whole.right, button.get_label()
            row = round(plot.y(plot.values.ticks[len(plot.values.ticks) // 2]))
            assert other[row][round(first.right) + 10] != (255, 255, 255), button.get_label()
        buttons[0].set_active(True)
        again, _whole, pixels_again = drawn()
        assert again == first and pixels_again == pixels
    finally:
        win.toplevel.destroy()
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)


def test_the_bar_of_the_chart_s_switch_has_no_background_under_the_pointer(monkeypatch):
    """Only the buttons have one: beside them, under the pointer, the page as above the bar."""
    from gi.repository import Gtk

    program_style()
    win, page = page_of(monkeypatch, lapped_walk())
    present(win)
    try:
        chart = chart_of(page)  # under the top of the page: scrolled up to it
        _ok, where = chart.compute_bounds(content_of(page))
        scrolled_of(chart).get_vadjustment().set_value(where.get_y() - 40)
        top = chart.get_first_child()
        child = top.get_first_child()
        child.set_state_flags(Gtk.StateFlags.PRELIGHT, False)
        turn(0.2)
        last = child.get_child().get_last_child()  # the last of the switch's buttons
        _ok, place = last.compute_bounds(win.toplevel)
        _ok, bar = top.compute_bounds(win.toplevel)
        x = round(place.get_x() + place.get_width() + 40)
        pixels = colours_of(win.toplevel)
        beside = pixels[round(place.get_y() + place.get_height() / 2)][x]
        above = pixels[round(bar.get_y()) - 3][x]
        assert beside == above
    finally:
        win.toplevel.destroy()


# --- the details -----------------------------------------------------------------------------


def detail_section(page):
    from openexpress.gui.activity_details import DetailsList

    found = [w for w in descendants(page) if isinstance(w, DetailsList)]
    return found[0] if found else None


def with_details(data):
    """The activity with details as a device keeps them (made-up): its elapsed time with a
    pause of five minutes, its descent, minimum heart rate and strides."""
    import dataclasses

    return dataclasses.replace(data, elapsed_time=data.timer_time + 300, descent=12,
                               min_heart_rate=86, cycles=1300.0)


def test_the_details_closed_at_the_end_of_the_page(monkeypatch):
    """The last section, under the training effect, closed; when opened its rows in their
    order, each its name and its value. The moving time is worked out from the records: the
    walk's last record is two seconds before the end of its timer time."""
    data = with_details(with_effect(zoned(lapped_walk())))
    _win, page = page_of(monkeypatch, data)
    shown = detail_section(page)
    assert shown is not None and order_of(shown) > order_of(effect_section(page))
    assert shown.get_next_sibling() is None
    assert shown.expander.get_title() == "Details" and not shown.expander.get_expanded()
    assert [(r.get_title(), r.value.get_label()) for r in shown.rows] == [
        ("Elapsed Time", "48:20"), ("Moving Time", "43:18"), ("Total Descent", "12 m"),
        ("Average Moving Pace", "13:19 /km"), ("Steps", "2600"), ("Heart Rate", "86–120 bpm")]
    assert not any(seen(r, page) for r in shown.rows)
    shown.expander.set_expanded(True)
    assert all(seen(r, page) for r in shown.rows)
    assert [r.value.get_label() for r in shown.rows[:2]] == ["48:20", "43:18"]


def test_no_details_without_them_in_the_file(monkeypatch):
    """A workout whose file gives only what its tiles show."""
    _win, page = page_of(monkeypatch, plateaus(), sport=TRAINING)
    assert detail_section(page) is None and "Details" not in labels(page)


@pytest.mark.parametrize("dark", [False, True])
def test_the_cursor_on_the_map_is_the_colour_of_the_chart_s(dark):
    """The marker of the chart's cursor on the map is drawn in the accent colour of the chart's
    cursor and line, in either style."""
    import cairo
    from gi.repository import Adw

    from openexpress.gui import activity_chart, activity_map

    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT)
    try:
        surface = cairo.ImageSurface(cairo.FORMAT_RGB24, 20, 20)
        activity_map._draw_cursor(None, cairo.Context(surface), 20, 20)
        surface.flush()
        data, stride = surface.get_data(), surface.get_stride()
        blue, green, red = data[10 * stride + 40:10 * stride + 43]
        accent = activity_chart.accent_colour()  # the chart's own
        off = max(abs(drawn - c * 255)
                  for drawn, c in zip((red, green, blue), (accent.red, accent.green, accent.blue)))
        assert off <= 1  # cairo rounds a colour its own way
    finally:
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)


@pytest.mark.parametrize("dark", [False, True])
def test_without_the_accent_colours_a_line_is_in_the_blue_of_the_style(dark, monkeypatch):
    """Before libadwaita 1.6 (no accent colours) the chart's line is in libadwaita's blue for a
    line on the window of the style: lighter in the dark style, and at 3:1 at least from the
    window's background in either."""
    from types import SimpleNamespace

    from gi.repository import Adw

    from openexpress.gui import activity_colours

    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT)
    try:
        monkeypatch.setattr(activity_colours, "Adw", SimpleNamespace(StyleManager=Adw.StyleManager))
        line = activity_colours.accent_colour()
        other = activity_colours.LINE_BLUE[not dark]
    finally:
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)
    ours = "#" + "".join(f"{round(c * 255):02x}" for c in (line.red, line.green, line.blue))
    window = "#222226" if dark else "#fafafb"  # the window's background
    lighter_in_the_dark = (luminance(ours) > luminance(other)) == dark
    least = contrast(ours, window)
    assert lighter_in_the_dark
    assert least >= NON_TEXT_CONTRAST


# --- the elevation profile -------------------------------------------------------------------

RUNNING = 1


def a_climb():
    """Twenty minutes of a run up a hill and down again (made-up), a record each second at
    about 3 m/s: from 100 m up to about 160 m at its middle and down, small bumps on the way;
    for 100 s after 13:20 the barometer gives no elevation (a gap along 300 m); the heart rate
    from 120 up to 159 bpm."""
    import math

    from openexpress import fit

    begin = START + FIT_EPOCH
    samples = tuple(fit.Sample(
        begin + s, distance=s * 3.0, speed=3.0, heart_rate=120 + 40 * s // 1200,
        altitude=None if 800 <= s < 900 else round(
            100 + 60 * math.sin(math.pi * s / 1199) + 1.5 * math.sin(s / 17), 1),
        latitude=51.5 + 0.00002 * s, longitude=-0.16 + 0.00003 * s) for s in range(1200))
    return fit.ActivityData(fit.FileState.WHOLE, start=begin, sport=RUNNING, timer_time=1200.0,
                            elapsed_time=1200.0, distance=3597.0, avg_speed=3.0,
                            avg_heart_rate=140, max_heart_rate=159, samples=samples)


def a_workout_with_a_barometer():
    """Half an hour of a workout indoors (made-up): only the barometer's elevation, a record
    every 2 s, wavering by less than a metre; no heart rate, no distance."""
    import math

    from openexpress import fit

    begin = START + FIT_EPOCH
    samples = tuple(fit.Sample(begin + s, altitude=round(212 + 0.4 * math.sin(s / 40), 1))
                    for s in range(0, 1800, 2))
    return fit.ActivityData(fit.FileState.WHOLE, start=begin, sport=TRAINING, timer_time=1800.0,
                            calories=210, samples=samples)


def elevation_of(page):
    (section,) = [w for w in descendants(page) if type(w).__name__ == "ElevationSection"]
    return section


def press(widget, keyval) -> None:
    from gi.repository import Gdk, Gtk

    assert controllers(widget, Gtk.EventControllerKey).emit("key-pressed", keyval, 0,
                                                            Gdk.ModifierType(0))


def scale_shortcuts(scale) -> dict:
    """GTK's own keys of a slider, as it binds them: its shortcuts without a modifier, by key."""
    from gi.repository import Gtk

    found = {}
    model = scale.observe_controllers()
    for controller in (model.get_item(i) for i in range(model.get_n_items())):
        if isinstance(controller, Gtk.ShortcutController):
            for shortcut in (controller.get_item(i) for i in range(controller.get_n_items())):
                trigger = shortcut.get_trigger()
                if isinstance(trigger, Gtk.KeyvalTrigger) and not trigger.get_modifiers():
                    found[trigger.get_keyval()] = shortcut
    return found


def test_page_up_and_page_down_move_forward_and_back_as_on_gtk_s_horizontal_slider(monkeypatch):
    """GTK's horizontal slider, its keys run as a key press runs them: Page Up raises its value
    and Page Down lowers it, as Right and Left; the profile and the chart move their cursor the
    same way."""
    from gi.repository import Gdk, Gtk

    scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=Gtk.Adjustment(
        value=50, lower=0, upper=100, step_increment=1, page_increment=10))
    keys, moved = scale_shortcuts(scale), {}
    for keyval in (Gdk.KEY_Page_Up, Gdk.KEY_Page_Down, Gdk.KEY_Right, Gdk.KEY_Left):
        scale.set_value(50)
        shortcut = keys[keyval]
        shortcut.get_action().activate(Gtk.ShortcutActionFlags.EXCLUSIVE, scale,
                                       shortcut.get_arguments())
        moved[keyval] = scale.get_value() - 50
    assert moved[Gdk.KEY_Page_Up] > 0 > moved[Gdk.KEY_Page_Down], moved
    assert moved[Gdk.KEY_Right] > 0 > moved[Gdk.KEY_Left], moved
    _win, page = page_of(monkeypatch, a_climb(), sport=RUNNING)
    area, chart = elevation_of(page).profile, chart_of(page).area
    for widget, where in ((area, lambda: area.profile.along[area.cursor]),
                          (chart, lambda: chart.cursor)):
        press(widget, Gdk.KEY_Home)
        first = where()
        press(widget, Gdk.KEY_Page_Up)
        forward = where()
        press(widget, Gdk.KEY_Page_Down)
        assert first < forward and where() < forward, type(widget).__name__


def line_of(pixels, colour, tolerance=2) -> set:
    """The places (x, y) of the pixels of this colour (red, green, blue)."""
    return {(x, y) for y, row in enumerate(pixels) for x, pixel in enumerate(row)
            if all(abs(pixel[k] - colour[k]) <= tolerance for k in range(3))}


def test_the_profile_is_drawn_lowest_at_the_bottom_highest_at_the_top_a_gap_left_open(
        monkeypatch):
    """Its line in the accent colour from edge to edge of its plot: the highest record level with
    the top of the line, the lowest with its bottom; no line where the barometer gave no
    elevation; the cursor a line down the plot at its record."""
    from gi.repository import Adw

    from openexpress.gui import activity_colours, activity_profile

    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
    win, page = page_of(monkeypatch, a_climb(), sport=RUNNING)
    present(win)
    try:
        area = elevation_of(page).profile
        until(lambda: area.get_width() > 0)
        turn(0.2)
        profile = area.profile
        plot = activity_profile.plot_of(area, area.get_width(), area.get_height())
        accent = activity_colours.accent_colour()
        pixels = colours_of(area, "#ffffff")
        found = line_of(pixels, tuple(round(c * 255) for c in (accent.red, accent.green,
                                                                accent.blue)))
        values = [v for v in profile.values if v is not None]
        rows = [y for _x, y in found]
        assert abs(min(rows) - plot.y(max(values))) <= 2, (min(rows), plot.y(max(values)))
        assert abs(max(rows) - plot.y(min(values))) <= 2, (max(rows), plot.y(min(values)))
        gap = [i for i, v in enumerate(profile.values) if v is None]
        left, right = (plot.x(activity_profile.place_of(profile, profile.along[i]))
                       for i in (gap[0] - 1, gap[-1] + 1))
        assert right - left > 20
        assert [x for x, _y in found if left + 3 < x < right - 3] == []
        record = 300
        area.place(record)
        turn(0.2)
        after = colours_of(area, "#ffffff")
        x = round(plot.x(activity_profile.place_of(profile, profile.along[record])))
        changed = [y for y in range(len(after)) if after[y][x] != pixels[y][x]]
        assert len(changed) >= 0.8 * (plot.bottom - plot.top), len(changed)
    finally:
        win.toplevel.destroy()
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)


@pytest.mark.parametrize("dark", [False, True], ids=["light", "dark"])
def test_the_profile_s_line_reads_on_its_card_in_every_accent_colour(monkeypatch, dark):
    """The line in the accent colour (as the chart's), 3:1 at least on the light card and the dark
    one in every accent colour of the desktop; drawn in that colour."""
    from gi.repository import Adw

    from openexpress.gui import activity_colours

    card = "#343437" if dark else "#ffffff"  # the dark: white at 8 % over #222226
    for accent in ACCENTS:
        colour = accent_drawn(accent, dark)
        drawn_hex = "#" + "".join(f"{round(c * 255):02x}" for c in (colour.red, colour.green,
                                                                    colour.blue))
        assert contrast(drawn_hex, card) >= NON_TEXT_CONTRAST, (accent, drawn_hex)
    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT)
    win, page = page_of(monkeypatch, a_climb(), sport=RUNNING)
    present(win)
    try:
        area = elevation_of(page).profile
        until(lambda: area.get_width() > 0)
        turn(0.2)
        accent = activity_colours.accent_colour()
        found = line_of(colours_of(area, card), tuple(round(c * 255) for c in (
            accent.red, accent.green, accent.blue)))
        assert len(found) > 200
    finally:
        win.toplevel.destroy()
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)


def test_the_keys_on_the_profile_move_the_chart_s_value_and_the_marker_on_the_map(monkeypatch):
    """The cursor put on the profile with the keyboard: its reading beside the title, the chart's
    value at the same record beside its switch, the marker on the map there; the chart tells the
    page nothing back."""
    from gi.repository import Gdk

    from openexpress.gui import activity_profile

    _win, page = page_of(monkeypatch, a_climb(), sport=RUNNING)
    section, chart, shown = elevation_of(page), chart_of(page), map_of(page)
    area, profile = section.profile, section.profile.profile
    told = []
    chart.connect("cursor-moved", lambda _chart, at: told.append(at))

    def marked_at(record) -> bool:
        point = shown.track.points[shown.track.times.index(profile.times[record])]
        return shown.marker.get_visible() and (
            shown.marker.get_latitude(), shown.marker.get_longitude()) == pytest.approx(point)

    press(area, Gdk.KEY_Right)  # no cursor yet: the first record
    assert section.said.get_label() == f"0.00{NB}km{NB}· 100{NB}m"
    assert chart.value_label.get_label().startswith(f"0:00{NB}· 120")
    assert marked_at(0)
    press(area, Gdk.KEY_End)
    last = len(profile.along) - 1
    assert area.cursor == last and marked_at(last)
    assert section.said.get_label() == activity_profile.cursor_text(profile, last)
    assert chart.value_label.get_label().startswith(f"19:59{NB}· ")
    press(area, Gdk.KEY_Page_Down)  # a tenth back
    record = area.cursor
    assert 1070 <= profile.times[record] <= 1090 and marked_at(record)
    assert chart.area.cursor == profile.times[record]
    assert told == []


def test_a_drag_on_the_chart_moves_the_cursor_of_the_profile_and_nothing_comes_back(
        monkeypatch):
    """The chart's cursor dragged: the profile shows it at the same record, its reading beside
    its title; it tells the page nothing (no loop), the chart told it once a move."""
    from gi.repository import Gtk

    win, page = page_of(monkeypatch, a_climb(), sport=RUNNING)
    present(win)
    try:
        section, chart = elevation_of(page), chart_of(page)
        until(lambda: chart.area.get_width() > 0)
        told, back = [], []
        chart.connect("cursor-moved", lambda _chart, at: told.append(at))
        section.connect("cursor-moved", lambda _section, at: back.append(at))
        drag = controllers(chart.area, Gtk.GestureDrag)
        drag.emit("drag-begin", chart.area.get_width() / 2, 100)
        drag.emit("drag-update", chart.area.get_width() / 8, 0)
        area = section.profile
        assert len(told) == 2 and back == []
        assert area.profile.times[area.cursor] == chart.area.cursor == told[-1]
        assert section.said.get_label() == area.reading()
        assert re.fullmatch(rf"[0-9]\.[0-9]{{2}}{NB}km{NB}· 1[0-6][0-9]{NB}m",
                            section.said.get_label()), section.said.get_label()
    finally:
        win.toplevel.destroy()


def test_the_page_opens_once_its_elevation_saying_the_range_until_a_cursor(monkeypatch):
    """The page from "Reading…" to its content once; beside the title of the elevation its lowest
    and highest point, then the reading of each cursor in turn: one placed on the chart, then one
    on the profile."""
    from gi.repository import Gdk

    from openexpress.gui import activity_page

    views = []
    real = activity_page.ActivityView

    class Recorded(real):
        def __init__(self, *args, **named):
            super().__init__(*args, **named)
            views.append(self.stack.get_visible_child_name())
            self.stack.connect("notify::visible-child-name",
                               lambda stack, _pspec: views.append(stack.get_visible_child_name()))

    monkeypatch.setattr(activity_page, "ActivityView", Recorded)
    _win, page = page_of(monkeypatch, a_climb(), sport=RUNNING)
    assert views == ["loading", "content"], views
    section = elevation_of(page)
    said = [section.said.get_label()]
    section.said.connect("notify::label", lambda label, _pspec: said.append(label.get_label()))
    chart_of(page).area.place(600)
    press(section.profile, Gdk.KEY_Home)
    assert said[0] == f"100{NB}m lowest{NB}· 161{NB}m highest", said
    assert said[1:] == [f"1.80{NB}km{NB}· 159{NB}m", f"0.00{NB}km{NB}· 100{NB}m"], said
    assert views == ["loading", "content"]


def test_the_profile_and_the_chart_are_sliders_for_a_screen_reader(monkeypatch):
    """Both have the role of a slider: the profile named "Elevation along the distance", its value
    the distance of the cursor in kilometres, its words the reading (the lowest and the highest
    point until a cursor); the chart's value its time, its words the line beside its switch."""
    from gi.repository import Gdk, Gtk

    from openexpress.gui import activity_chart, activity_profile

    told = {"profile": [], "chart": []}
    for name, kind in (("profile", activity_profile.ElevationProfile),
                       ("chart", activity_chart.ChartArea)):
        def record(self, properties, values, name=name, real=kind.update_property):
            told[name].append(dict(zip(properties, values, strict=True)))
            return real(self, properties, values)

        monkeypatch.setattr(kind, "update_property", record)
    _win, page = page_of(monkeypatch, a_climb(), sport=RUNNING)
    section, chart = elevation_of(page), chart_of(page)
    P = Gtk.AccessibleProperty
    assert section.profile.get_accessible_role() == Gtk.AccessibleRole.SLIDER
    assert chart.area.get_accessible_role() == Gtk.AccessibleRole.SLIDER
    first = told["profile"][0]
    assert first[P.LABEL] == "Elevation along the distance"
    assert (first[P.VALUE_MIN], first[P.VALUE_MAX]) == (0.0, pytest.approx(3.597))
    assert first[P.VALUE_TEXT] == section.said.get_label()
    assert told["chart"][0][P.LABEL] == "Heart rate over time"
    assert told["chart"][0][P.VALUE_MAX] == 1199.0
    press(section.profile, Gdk.KEY_Home)
    assert told["profile"][-1] == {P.VALUE_NOW: 0.0, P.VALUE_TEXT: f"0.00{NB}km{NB}· 100{NB}m"}
    last = told["chart"][-1]
    assert last[P.VALUE_NOW] == 0.0 and last[P.VALUE_TEXT] == chart.value_label.get_label()


def test_without_heart_rate_or_pace_the_profile_along_the_time_and_no_chart_nor_its_line(
        monkeypatch):
    """A workout with the barometer's elevation alone: the profile along the time ("Elevation over
    time" for a screen reader), no chart, and no line saying there is none (the profile is
    there)."""
    from openexpress.gui import activity_profile

    _win, page = page_of(monkeypatch, a_workout_with_a_barometer(), sport=TRAINING)
    profile = elevation_of(page).profile
    assert type(profile).__name__ == "ElevationProfile" and profile.profile.by == "time"
    assert chart_of(page) is None
    assert "No heart rate, elevation or speed in this activity" not in labels(page)
    assert activity_profile.tick_text(profile.profile, 600, 300) == "10:00"


@pytest.mark.parametrize("language", ["en", "pl"])
def test_the_profile_in_the_narrowest_window(monkeypatch, language):
    """At 360 px: the page no wider, two to four values on each axis of the profile, those of the
    distance TICK_GAP apart and within the widget, the elevations apart; the header of the
    elevation as tall whatever its reading; nothing said by Adwaita or GTK."""
    from itertools import pairwise

    from fakes import gtk_complaints
    from gi.repository import GLib, Gtk

    from openexpress import i18n
    from openexpress.gui import activity_chart, activity_profile

    i18n.setup(language)
    try:
        with gtk_complaints(("Adwaita", "Gtk", "GLib", "GLib-GObject")) as said:
            win, page = page_of(monkeypatch, a_climb(), sport=RUNNING)
            win.toplevel.set_default_size(360, 800)
            win.toplevel.present()
            for _ in range(200):
                GLib.MainContext.default().iteration(False)
            try:
                area = elevation_of(page).profile
                until(lambda: area.get_width() > 0)
                turn(0.2)
                least = win.navigation.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
                assert least <= 360, least
                width, height = area.get_width(), area.get_height()
                assert width <= 340, width
                plot = activity_profile.plot_of(area, width, height)
                profile = area.profile
                assert 2 <= len(plot.times.ticks) <= 4 and 2 <= len(plot.values.ticks) <= 4
                boxes = []
                for value in plot.times.ticks:
                    wide = activity_chart.axis_layout(area, activity_profile.tick_text(
                        profile, value, plot.times.step)).get_pixel_size()[0]
                    boxes.append((plot.x(value) - wide / 2, plot.x(value) + wide / 2))
                assert boxes[0][0] >= 0 and boxes[-1][1] <= width, boxes
                assert all(b[0] - a[1] >= activity_profile.TICK_GAP
                           for a, b in pairwise(boxes)), boxes
                tall = activity_chart.axis_layout(area, "0").get_pixel_size()[1]
                ys = sorted(plot.y(v) for v in plot.values.ticks)
                assert all(b - a >= tall for a, b in pairwise(ys)), ys
                # The reading never moves the page: the header as tall before a cursor, on the
                # first record, on the last, and without a record.
                header = elevation_of(page).header
                heights = [header.get_height()]
                for record in (0, len(profile.along) - 1, None):
                    area.place(record)
                    turn(0.2)
                    heights.append(header.get_height())
                assert len(set(heights)) == 1, heights
            finally:
                win.toplevel.destroy()
        assert said == [], said
    finally:
        i18n.setup("en")


# --- a lap chosen on the elevation profile ---------------------------------------------------


def intervals_on_a_track():
    """Twenty times 400 m on a track at 5 m/s, each followed by a minute standing still (made-up),
    a record each second, the device's lap at each start and each stop: forty laps over 8 km, half
    of them going nowhere; the barometer's elevation wavering by two metres."""
    import math

    from openexpress import fit

    begin = START + FIT_EPOCH
    samples = []
    for s in range(2801):
        bout, into = divmod(s, 140)
        distance = 400.0 * bout + (5.0 * into if into < 80 else 400.0)
        angle = 2 * math.pi * distance / 400
        samples.append(fit.Sample(begin + s, distance=distance, speed=5.0 if into < 80 else 0.0,
                                  heart_rate=150 if into < 80 else 120,
                                  altitude=round(100 + 2 * math.sin(2 * math.pi * distance / 8000),
                                                 1),
                                  latitude=51.5 + 0.0005 * math.sin(angle),
                                  longitude=-0.16 + 0.0008 * math.cos(angle)))
    laps = []
    for bout in range(20):
        laps.append(fit.Lap(begin + 140 * bout, 80.0, 80.0, 400.0, 5.0, 150, 155))
        laps.append(fit.Lap(begin + 140 * bout + 80, 60.0, 60.0, 0.0, 0.0, 120, 140))
    return fit.ActivityData(fit.FileState.WHOLE, start=begin, sport=RUNNING, timer_time=2800.0,
                            elapsed_time=2800.0, distance=8000.0, avg_speed=2.86,
                            avg_heart_rate=137, max_heart_rate=155, samples=tuple(samples),
                            laps=tuple(laps))


def shown_at(win, width: int) -> None:
    from gi.repository import GLib

    win.toplevel.set_default_size(width, 800)
    win.toplevel.present()
    for _ in range(200):
        GLib.MainContext.default().iteration(False)


def band_drawn(area, before, after) -> list[int]:
    """How much each column of the profile's plot changed between two pictures of it: the median
    over the rows of the plot of the change of its pixels (their three colours together)."""
    from openexpress.gui import activity_profile

    plot = activity_profile.plot_of(area, area.get_width(), area.get_height())
    rows = range(round(plot.top) + 2, round(plot.bottom) - 2)
    return [sorted(sum(abs(after[y][x][k] - before[y][x][k]) for k in range(3))
                   for y in rows)[len(rows) // 2] for x in range(len(before[0]))]


def columns_of(changes) -> list[int]:
    return [x for x, change in enumerate(changes) if change > 0]


def expected_band(area, stretch) -> tuple[int, int]:
    """The columns the band of `stretch` covers, as the profile places it."""
    from openexpress.gui import activity_profile

    plot = activity_profile.plot_of(area, area.get_width(), area.get_height())
    left, right = activity_profile.band(stretch, area.profile.length, plot.right - plot.left)
    return round(plot.left + left), round(plot.left + right) - 1


def test_a_lap_chosen_is_a_band_on_the_profile_with_its_edges_as_on_the_chart_and_the_map(
        monkeypatch):
    """A row of the laps chosen: its lap from its first record to its last on the profile, a band
    behind the line with its edges stronger than its middle, nothing outside it; the chart and the
    map show the same lap. Another row moves the band, the same row again takes it off."""
    from gi.repository import Adw

    from openexpress.gui import activity_colours
    from openexpress.gui.activity_laps import lap_span

    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
    data = lapped_walk()
    win, page = page_of(monkeypatch, data)
    shown_at(win, 1000)
    try:
        area, chart, shown = elevation_of(page).profile, chart_of(page), map_of(page)
        until(lambda: area.get_width() > 0)
        turn(0.2)
        before = colours_of(area, "#ffffff")
        rows = lap_rows(page)
        rows[1].emit("activated")
        turn(0.2)
        span = lap_span(data.laps[1], data.samples[0].time)
        assert chart.area.lap == span and shown.path.chosen == span
        assert area.lap is not None
        assert abs(area.lap[0] - 1000) <= 2.5 and abs(area.lap[1] - 2000) <= 2.5, area.lap
        after = colours_of(area, "#ffffff")
        changes = band_drawn(area, before, after)
        found = columns_of(changes)
        first, last = expected_band(area, area.lap)
        assert found == list(range(found[0], found[-1] + 1)), found  # one band
        assert abs(found[0] - first) <= 1 and abs(found[-1] - last) <= 1, (found, first, last)
        middle = changes[(found[0] + found[-1]) // 2]
        assert changes[found[0]] > middle and changes[found[-1]] > middle, (
            changes[found[0]], middle, changes[found[-1]])
        accent = activity_colours.accent_colour()
        line = line_of(after, tuple(round(c * 255) for c in (accent.red, accent.green,
                                                             accent.blue)))
        assert [x for x, _y in line if found[0] < x < found[-1]], "the line over the band"
        rows[2].emit("activated")  # another: moved
        turn(0.2)
        moved = columns_of(band_drawn(area, before, colours_of(area, "#ffffff")))
        assert moved[0] > found[-1], (moved[0], found[-1])
        rows[2].emit("activated")  # again: taken off
        turn(0.2)
        assert area.lap is None and chart.area.lap is None and shown.path.chosen is None
        assert colours_of(area, "#ffffff") == before
    finally:
        win.toplevel.destroy()
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)


def test_one_lap_of_the_device_its_kilometres_each_a_kilometre_on_the_profile(monkeypatch):
    """A walk the device kept as one lap: kilometres in its place; the second chosen is a band
    from 1 km to 2 km on the profile, its share of the plot's width."""
    from gi.repository import Adw

    from openexpress.gui import activity_profile

    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
    win, page = page_of(monkeypatch, lapped_walk(device_laps=False))
    shown_at(win, 1000)
    try:
        area = elevation_of(page).profile
        until(lambda: area.get_width() > 0)
        turn(0.2)
        before = colours_of(area, "#ffffff")
        rows = lap_rows(page)
        assert rows[1].get_title() == "Kilometre 2"
        rows[1].emit("activated")
        turn(0.2)
        assert abs(area.lap[0] - 1000) <= 2.5 and abs(area.lap[1] - 2000) <= 2.5, area.lap
        found = columns_of(band_drawn(area, before, colours_of(area, "#ffffff")))
        plot = activity_profile.plot_of(area, area.get_width(), area.get_height())
        share = (plot.right - plot.left) * 1000 / area.profile.length
        assert abs(len(found) - share) <= 2, (len(found), share)
    finally:
        win.toplevel.destroy()
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)


@pytest.mark.parametrize("width", [1000, 360])
def test_forty_laps_each_its_band_a_minute_standing_still_two_pixels_with_its_edges(
        monkeypatch, width):
    """Intervals on a track, forty laps: 400 m is a band its share of the plot wide; a minute
    standing still, no distance at all, is a band of two pixels, both of them its edges, in the
    wide window and the narrowest; the same row again takes it off."""
    from gi.repository import Adw

    from openexpress.gui import activity_profile

    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
    win, page = page_of(monkeypatch, intervals_on_a_track(), sport=RUNNING)
    shown_at(win, width)
    try:
        area = elevation_of(page).profile
        until(lambda: area.get_width() > 0)
        turn(0.2)
        plot = activity_profile.plot_of(area, area.get_width(), area.get_height())
        before = colours_of(area, "#ffffff")
        rows = lap_rows(page)
        assert len(rows) == 40
        rows[2].emit("activated")  # the second 400 m
        turn(0.2)
        assert area.lap == (400.0, 800.0)
        found = columns_of(band_drawn(area, before, colours_of(area, "#ffffff")))
        share = (plot.right - plot.left) * 400 / 8000
        assert abs(len(found) - share) <= 2, (len(found), share)
        rows[3].emit("activated")  # the minute standing still after it
        turn(0.2)
        assert area.lap == (800.0, 800.0)
        changes = band_drawn(area, before, colours_of(area, "#ffffff"))
        found = columns_of(changes)
        assert len(found) == activity_profile.MIN_BAND and found[1] == found[0] + 1, found
        x = round(plot.x(activity_profile.place_of(area.profile, 800.0)))
        assert found[0] <= x <= found[1] + 1, (found, x)
        rows[3].emit("activated")
        turn(0.2)
        assert area.lap is None and colours_of(area, "#ffffff") == before
    finally:
        win.toplevel.destroy()
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)


# --- what GTK says -----------------------------------------------------------------------------


def terminal_complaints(err: str) -> list[str]:
    """The warnings and criticals of GTK, Adwaita and GLib on the terminal (GTK says its own with
    structured logging, which a log handler of a domain does not hear)."""
    return [line for line in err.splitlines()
            if re.search(r"\b(Gtk|Adwaita|GLib|GLib-GObject)-(WARNING|CRITICAL) \*\*", line)]


@pytest.mark.parametrize("width", [1000, 360])
def test_the_page_of_an_activity_says_nothing_on_the_terminal(monkeypatch, capfd, width):
    """The page opened, laid out wide and in the narrowest window, its cursor moved on the
    profile and on the chart and a lap chosen: GTK says nothing on the terminal."""
    from gi.repository import Gdk

    capfd.readouterr()
    win, page = page_of(monkeypatch, intervals_on_a_track(), sport=RUNNING)
    shown_at(win, width)
    try:
        area, chart = elevation_of(page).profile, chart_of(page)
        until(lambda: area.get_width() > 0)
        for widget in (area, chart.area):
            for keyval in (Gdk.KEY_Home, Gdk.KEY_Page_Up, Gdk.KEY_End):
                press(widget, keyval)
                turn(0.05)
        lap_rows(page)[3].emit("activated")
        turn(0.2)
    finally:
        win.toplevel.destroy()
    said = terminal_complaints(capfd.readouterr().err)
    assert said == [], said



# --- the series that colours the track ---------------------------------------------------------

CYCLING = 2


def map_buttons(page) -> list:
    """The buttons of the series under the map, in their order."""
    from gi.repository import Gtk

    return [w for w in descendants(map_of(page).legend.buttons)
            if isinstance(w, Gtk.ToggleButton)]


def pressed(page) -> list[bool]:
    return [b.get_active() for b in map_buttons(page)]


def without(data, **gone):
    """The activity `data` with these fields of each record taken off (None)."""
    import dataclasses

    return dataclasses.replace(data, samples=tuple(dataclasses.replace(s, **gone)
                                                   for s in data.samples))


def test_the_track_coloured_by_the_series_chosen_under_the_map_not_by_the_chart(monkeypatch):
    """A button for each series the records have, in the chart's order, the elevation too; the
    first pressed. Elevation pressed: the track in the colours of its elevation, the legend says
    it with its ends, the choice kept in gui.json; the chart's switch moves neither."""
    from openexpress.gui import activity_colours
    from openexpress.gui.activity_chart import chart_series
    from openexpress.gui.gui_settings import load_gui_settings
    from openexpress.gui.words import chart_value_text

    data = lapped_walk()
    _win, page = page_of(monkeypatch, data)
    shown, chart = map_of(page), chart_of(page)
    legend = shown.legend
    assert [b.get_label() for b in map_buttons(page)] == ["Heart rate", "Elevation", "Pace"]
    assert pressed(page) == [True, False, False]
    by_heart = shown.path.colours
    chart.show("pace")
    assert legend.name.get_label() == "Track colour: heart rate"
    assert shown.path.colours == by_heart
    map_buttons(page)[1].emit("clicked")
    assert pressed(page) == [False, True, False]
    heights = next(s for s in chart_series(data) if s.kind == "elevation")
    assert legend.name.get_label() == "Track colour: elevation"
    assert (legend.low.get_label(), legend.high.get_label()) == tuple(
        chart_value_text("elevation", v, heights.units)
        for v in activity_colours.scale_ends(heights))
    assert shown.path.colours == activity_colours.point_colours(shown.path.times, heights)
    assert load_gui_settings()[activity_colours.SERIES_SETTING] == "elevation"
    assert chart.area.series.kind == "pace"


def test_the_series_chosen_is_kept_for_the_next_page_a_pace_as_a_ride_s_speed(monkeypatch):
    """Elevation chosen: the next page opens with the track by its elevation. Pace chosen on a
    walk: a ride opens with its speed, the same choice."""
    import dataclasses

    from openexpress.gui import activity_colours
    from openexpress.gui.gui_settings import load_gui_settings

    _win, page = page_of(monkeypatch, lapped_walk())
    map_buttons(page)[1].emit("clicked")
    _win, page = page_of(monkeypatch, lapped_walk())
    assert pressed(page) == [False, True, False]
    assert map_of(page).legend.name.get_label() == "Track colour: elevation"
    map_buttons(page)[2].emit("clicked")
    assert load_gui_settings()[activity_colours.SERIES_SETTING] == "speed"
    _win, page = page_of(monkeypatch, dataclasses.replace(lapped_walk(), sport=CYCLING),
                         sport=CYCLING)
    assert [b.get_label() for b in map_buttons(page)] == ["Heart rate", "Elevation", "Speed"]
    assert pressed(page) == [False, False, True]
    assert map_of(page).legend.name.get_label() == "Track colour: speed"


@pytest.mark.parametrize("kept", ["elevation", ["not", "a", "series"]])
def test_a_choice_the_activity_has_not_the_first_series_and_the_choice_stays(monkeypatch, kept):
    """Elevation kept, an activity without one (or gui.json saying nothing it knows): its first
    series pressed; gui.json as it was until a button is pressed."""
    from openexpress.gui import activity_colours
    from openexpress.gui.gui_settings import load_gui_settings, update_gui_settings

    update_gui_settings(**{activity_colours.SERIES_SETTING: kept})
    _win, page = page_of(monkeypatch, without(lapped_walk(), altitude=None))
    assert [b.get_label() for b in map_buttons(page)] == ["Heart rate", "Pace"]
    assert pressed(page) == [True, False]
    assert map_of(page).legend.name.get_label() == "Track colour: heart rate"
    assert load_gui_settings()[activity_colours.SERIES_SETTING] == kept


def test_the_colours_off_no_buttons_and_one_series_none(monkeypatch):
    """Colours off: the switch alone, no buttons; on again, the buttons back. A track with only
    a heart rate: no buttons, the legend names it."""
    _win, page = page_of(monkeypatch, lapped_walk())
    legend = map_of(page).legend
    assert seen(legend.buttons, page)
    legend.switch.set_active(False)
    assert not seen(legend.buttons, page) and seen(legend.switch, page)
    legend.switch.set_active(True)
    assert seen(legend.buttons, page)
    _win, page = page_of(monkeypatch, without(lapped_walk(), altitude=None, distance=None,
                                              speed=None))
    legend = map_of(page).legend
    assert map_buttons(page) == [] and not seen(legend.buttons, page)
    assert seen(legend.name, page) and legend.name.get_label() == "Track colour: heart rate"


def test_the_buttons_under_the_map_are_a_group_named_by_what_colours_the_track(monkeypatch,
                                                                              recwarn):
    """For a screen reader: a group, named by the legend's words ("Track colour: heart rate"),
    of toggle buttons, one pressed; GTK takes the name without a word against it."""
    from gi.repository import Gtk

    told = []

    def record(self, relations, values, real=Gtk.Box.update_relation):
        told.append((self, list(relations), values))
        return real(self, relations, values)

    monkeypatch.setattr(Gtk.Box, "update_relation", record)
    _win, page = page_of(monkeypatch, lapped_walk())
    legend = map_of(page).legend
    assert legend.buttons.get_accessible_role() == Gtk.AccessibleRole.GROUP
    named = [(relations, [v.get_objects() for v in values]) for widget, relations, values in told
             if widget is legend.buttons]
    assert named == [([Gtk.AccessibleRelation.LABELLED_BY], [[legend.name]])], named
    assert Gtk.test_accessible_has_relation(legend.buttons, Gtk.AccessibleRelation.LABELLED_BY)
    assert [str(w.message) for w in recwarn] == []
    assert all(isinstance(b, Gtk.ToggleButton) for b in map_buttons(page))


@pytest.mark.parametrize("width", [1000, 360])
def test_the_legend_one_line_wide_and_each_part_under_the_other_narrow(monkeypatch, width):
    """1000 px: the buttons, the name, the ends and the switch on one line, in that order. 360 px:
    the buttons on the first line, the name under them, the ends under it and the switch last,
    all within the legend; the page no wider."""
    from itertools import pairwise

    from gi.repository import Gtk

    win, page = page_of(monkeypatch, lapped_walk())
    shown_at(win, width)
    try:
        legend = map_of(page).legend
        until(lambda: legend.get_width() > 0)
        turn(0.2)
        parts = [legend.buttons, legend.name, legend.low, legend.switch]
        boxes = [part.compute_bounds(legend)[1] for part in parts]
        if width == 1000:
            middles = [b.get_y() + b.get_height() / 2 for b in boxes]
            assert max(middles) - min(middles) <= 4, middles
            assert all(a.get_x() + a.get_width() <= b.get_x() for a, b in pairwise(boxes))
        else:
            assert all(b.get_y() >= a.get_y() + a.get_height() - 1 for a, b in pairwise(boxes)), [
                (b.get_y(), b.get_height()) for b in boxes]
            assert all(b.get_x() + b.get_width() <= legend.get_width() + 0.5 for b in boxes)
            least = win.navigation.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
            assert least <= 360, least
    finally:
        win.toplevel.destroy()


# --- the frame of the focus, high contrast and a finger ---------------------------------------


@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize("accent", ACCENTS)
def test_the_frame_of_the_focus_of_the_profile_stands_out_on_its_card_in_each_accent_colour(
        monkeypatch, in_the_window, accent, dark):
    """On its card, as drawn, on all four sides, for every accent colour of the desktop and the
    blue of a libadwaita that has none: 3:1 at least."""
    from gi.repository import Adw

    colour = accent_drawn(accent, dark)
    in_the_window("accent_colour", lambda: colour)
    card = "#343437" if dark else "#ffffff"
    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT)
    win, page = page_of(monkeypatch, a_climb(), sport=RUNNING)
    shown_at(win, 1000)
    try:
        area = elevation_of(page).profile
        until(lambda: area.get_width() > 0)
        turn(0.2)
        without = colours_of(area, card)
        toplevel = area.get_root()
        toplevel.set_focus_visible(True)
        assert area.grab_focus()
        toplevel.set_focus_visible(True)
        turn(0.2)
        framed = colours_of(area, card)
        width, height = len(framed[0]), len(framed)
        edges = [(x, y) for x in range(width) for y in (0, 1, height - 2, height - 1)]
        edges += [(x, y) for y in range(height) for x in (0, 1, width - 2, width - 1)]
        on_the_card = [(x, y) for x, y in edges if hex_of(without[y][x]) == card]
        assert len(on_the_card) > 0.8 * len(edges)  # but for the words the frame passes over
        found = [contrast(hex_of(framed[y][x]), card) for x, y in on_the_card]
        assert min(found) >= NON_TEXT_CONTRAST, (accent, round(min(found), 2))
    finally:
        win.toplevel.destroy()
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)


@pytest.mark.parametrize("dark", [False, True])
def test_the_map_has_the_frame_of_the_focus_from_the_keyboard_and_none_from_a_click(x_input,
                                                                                    dark):
    """The map is a stop of Tab as the profile and the chart under it are: with the focus Tab
    gives it, a frame on its four sides that stands out from what the map shows there, 3:1 at
    least, and nothing else of it changed; a click on it draws none."""
    from gi.repository import Adw

    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT)
    program_style()
    shown, toplevel = a_map()
    try:
        area = shown.map
        toplevel.set_focus(None)
        background = "#222226" if dark else "#fafafb"
        without = colours_of(area, background)
        width, height = len(without[0]), len(without)
        edges = [(x, y) for x in range(width) for y in (0, 1, height - 2, height - 1)]
        edges += [(x, y) for y in range(2, height - 2) for x in (0, 1, width - 2, width - 1)]
        inside = [(x, y) for x in range(2, width - 2) for y in range(2, height - 2)]
        x_input.move(*on_screen(area, width / 4, height / 2))
        x_input.click()
        assert not area.has_visible_focus() and colours_of(area, background) == without
        # GTK itself takes the frame of any focus away three seconds after the last key:
        # looked at straight after it.
        for _ in range(6):
            x_input.key("Tab")
            if area.has_visible_focus():
                break
        framed = colours_of(area, background)
        assert area.has_visible_focus()
        found = [contrast(hex_of(framed[y][x]), hex_of(without[y][x])) for x, y in edges]
        assert min(found) >= NON_TEXT_CONTRAST, round(min(found), 2)
        assert all(framed[y][x] == without[y][x] for x, y in inside)
    finally:
        toplevel.destroy()
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)


def what_is_drawn(draw, area):
    """What the draw function of `area` does, drawn on an image of its size: each stroke (its
    colour with its strength, its width) and each colour taken, in their order."""
    import cairo

    strokes, sources = [], []

    class Recording(cairo.Context):
        def set_source_rgba(self, red, green, blue, alpha=1.0):
            sources.append(tuple(round(c, 3) for c in (red, green, blue, alpha)))
            super().set_source_rgba(red, green, blue, alpha)

        def stroke(self):
            strokes.append((sources[-1], self.get_line_width()))
            super().stroke()

    width, height = area.get_width(), area.get_height()
    draw(area, Recording(cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)), width, height)
    return strokes, sources


@pytest.mark.parametrize("high", [False, True], ids=["usual", "high-contrast"])
def test_with_high_contrast_the_lines_are_thicker_and_the_axes_words_in_full(
        monkeypatch, in_the_window, high):
    """The desktop asking for high contrast: the line of the profile and of the chart three pixels
    wide (else two), the words of their axes in the full colour of the text (else at
    TEXT_SHADE)."""
    from openexpress.gui import activity_chart, activity_colours, activity_profile

    in_the_window("high_contrast", lambda: high)
    win, page = page_of(monkeypatch, a_climb(), sport=RUNNING)
    shown_at(win, 1000)
    try:
        profile, chart = elevation_of(page).profile, chart_of(page).area
        until(lambda: profile.get_width() > 0 and chart.get_width() > 0)
        accent = activity_colours.accent_colour()
        line = tuple(round(c, 3) for c in (accent.red, accent.green, accent.blue, 1.0))
        for draw, area in ((activity_profile._draw, profile), (activity_chart._draw, chart)):
            strokes, sources = what_is_drawn(draw, area)
            widths = {width for colour, width in strokes if colour == line}
            assert widths == {3 if high else 2}, (area, widths)
            fg = area.get_color()
            text = {colour[3] for colour in sources
                    if colour[:3] == tuple(round(c, 3) for c in (fg.red, fg.green, fg.blue))}
            assert (1.0 in text, activity_chart.TEXT_SHADE in text) == (high, not high), text
    finally:
        win.toplevel.destroy()


@pytest.mark.parametrize("high", [False, True], ids=["usual", "high-contrast"])
def test_with_high_contrast_a_lap_s_edges_two_pixels_in_the_full_accent_colour(
        monkeypatch, in_the_window, high):
    """A lap chosen on the profile: with high contrast its two edges two pixels wide each, in the
    accent colour itself; else a pixel each, fainter. A minute standing still: its two pixels."""
    from gi.repository import Adw

    from openexpress.gui import activity_colours, activity_profile

    in_the_window("high_contrast", lambda: high)
    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
    win, page = page_of(monkeypatch, intervals_on_a_track(), sport=RUNNING)
    shown_at(win, 1000)
    try:
        area = elevation_of(page).profile
        until(lambda: area.get_width() > 0)
        turn(0.2)
        plot = activity_profile.plot_of(area, area.get_width(), area.get_height())
        rows = range(round(plot.top) + 2, round(plot.bottom) - 2)
        accent = activity_colours.accent_colour()
        full = tuple(round(c * 255) for c in (accent.red, accent.green, accent.blue))

        def in_full(pixels, x) -> bool:
            middle = sorted((pixels[y][x][:3] for y in rows), key=sum)[len(rows) // 2]
            return all(abs(middle[k] - full[k]) <= 2 for k in range(3))

        rows_of = lap_rows(page)
        rows_of[2].emit("activated")  # 400 m
        turn(0.2)
        first, last = expected_band(area, area.lap)
        pixels = colours_of(area, "#ffffff")
        edges = [in_full(pixels, x) for x in (first, first + 1, last - 1, last)]
        assert edges == ([True] * 4 if high else [False] * 4), edges
        rows_of[3].emit("activated")  # standing still
        turn(0.2)
        first, last = expected_band(area, area.lap)
        pixels = colours_of(area, "#ffffff")
        assert last == first + 1
        assert [in_full(pixels, x) for x in (first, last)] == [high, high]
    finally:
        win.toplevel.destroy()
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)


def test_a_finger_moved_up_or_down_on_the_chart_or_the_profile_is_the_page_s(monkeypatch):
    """The page's scrolled window has the finger first: its gestures for a touchscreen are in the
    capture phase, one group with a pan up and down (a pan along its axis claims the finger, the
    gestures under it are cancelled and the page scrolls; any other way it is let go, to the
    chart's or the profile's drag). Theirs are in the bubble phase, after it, and claim nothing
    when the finger comes down."""
    import types

    from gi.repository import Gtk

    from openexpress.gui import activity_chart, activity_profile

    _win, page = page_of(monkeypatch, a_climb(), sport=RUNNING)
    chart, profile = chart_of(page).area, elevation_of(page).profile
    scrolled = chart.get_ancestor(Gtk.ScrolledWindow)
    assert scrolled is profile.get_ancestor(Gtk.ScrolledWindow)
    assert scrolled.get_kinetic_scrolling()
    assert scrolled.get_policy()[1] != Gtk.PolicyType.NEVER
    gestures = [g for g in controllers_of(scrolled) if isinstance(g, Gtk.Gesture)]
    (pan,) = [g for g in gestures if isinstance(g, Gtk.GesturePan)]
    assert pan.get_orientation() == Gtk.Orientation.VERTICAL
    assert all(g.get_touch_only() and g.get_propagation_phase() == Gtk.PropagationPhase.CAPTURE
               for g in gestures)
    assert all(pan.is_grouped_with(g) for g in gestures if g is not pan)
    claims = []
    for module, area in ((activity_chart, chart), (activity_profile, profile)):
        (drag,) = [g for g in controllers_of(area) if isinstance(g, Gtk.GestureDrag)]
        assert drag.get_propagation_phase() == Gtk.PropagationPhase.BUBBLE
        finger = types.SimpleNamespace(get_widget=lambda area=area: area,
                                       set_state=claims.append)
        module._drag_begin(finger, 40.0, 40.0)
    assert claims == []


def controllers_of(widget) -> list:
    model = widget.observe_controllers()
    return [model.get_item(i) for i in range(model.get_n_items())]


# --- a lap chosen on the chart -----------------------------------------------------------------


@pytest.mark.parametrize("high", [False, True], ids=["usual", "high-contrast"])
def test_a_lap_chosen_on_the_chart_is_a_band_with_its_edges_as_on_the_profile(
        monkeypatch, in_the_window, high):
    """The chart's band of a lap chosen (the second and the third kilometre of a walk, its heart
    rate a step higher each, so that its line crosses the band's edges level): one run of
    columns, its edges stronger than its middle (a pixel each, fainter); with high contrast two
    pixels each in the accent colour itself; nothing outside the lap."""
    from gi.repository import Adw

    from openexpress.gui import activity_chart, activity_colours

    in_the_window("high_contrast", lambda: high)
    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
    win, page = page_of(monkeypatch, lapped_walk())
    shown_at(win, 1000)
    try:
        area = chart_of(page).area
        until(lambda: area.get_width() > 0)
        turn(0.2)
        plot = activity_chart._plot(area, area.get_width(), area.get_height())
        rows = range(round(plot.top) + 2, round(plot.bottom) - 2)
        accent = activity_colours.accent_colour()
        full = tuple(round(c * 255) for c in (accent.red, accent.green, accent.blue))
        before = colours_of(area, "#ffffff")

        def middle_of(pixels, x):
            return sorted((pixels[y][x][:3] for y in rows), key=sum)[len(rows) // 2]

        for row in (1, 2):
            lap_rows(page)[row].emit("activated")
            turn(0.2)
            start, end = area.lap
            after = colours_of(area, "#ffffff")
            changes = [sum(abs(a - b) for a, b in zip(middle_of(after, x), middle_of(before, x),
                                                       strict=True))
                       for x in range(len(after[0]))]
            found = [x for x, change in enumerate(changes) if change > 0]
            assert found == list(range(found[0], found[-1] + 1)), found  # one band
            assert abs(found[0] - plot.x(start)) <= 1 and abs(found[-1] + 1 - plot.x(end)) <= 1, (
                found[0], found[-1], plot.x(start), plot.x(end))
            middle = changes[(found[0] + found[-1]) // 2]
            edges = (found[0], found[0] + 1, found[-1] - 1, found[-1])
            if high:
                assert all(middle_of(after, x) == full for x in edges), [
                    middle_of(after, x) for x in edges]
            else:
                assert changes[found[0]] > middle and changes[found[-1]] > middle, (
                    changes[found[0]], middle, changes[found[-1]])
                assert changes[found[0] + 1] == middle == changes[found[-1] - 1]
    finally:
        win.toplevel.destroy()
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)
