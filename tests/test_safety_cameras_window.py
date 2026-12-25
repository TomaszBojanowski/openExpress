"""The group Safety Cameras of the Maps page as the user comes to it: the real window with a
made-up navigator in a folder open (fakes.camera_navigator) and a made-up server of Garmin's
(fakes.CameraServer). Every name, part number, size, address and file is made up."""

import types

import pytest
import requests
from fakes import (
    CAMERAS,
    CameraServer,
    camera_navigator,
    descendants,
    map_entry,
    program_style,
    response,
    wait,
    xml_with,
)
from fakes import camera_region as region

from openexpress import safety_cameras as sc

pytestmark = pytest.mark.needs_display

NORTH, SOUTH, WEST = b"new north, longer" * 70, b"south" * 9, b"new west!!" * 40
BEFORE = {
    "006-D9001-00.gpi": b"old north", "006-D9001-00.unl": b"old code 1",
    "006-D9001-00.gma": b"old unlock file 1",
    "Other.gpi": b"points of the user's own",
}
OFFERED = map_entry("Made-up Map", "Garmin/Map.img", size=4_000_000)


def three_regions() -> CameraServer:
    """A server with three regions: 1 (NORTH) and 2 (SOUTH, the smallest) with an update, and
    3 marked to reinstall."""
    return CameraServer(region(1, NORTH), region(2, SOUTH), region(3, WEST, reinstall=True))


@pytest.fixture
def opened(monkeypatch, device_root, in_the_window, clock):
    """opened(server): the real window with the made-up navigator open, which takes safety
    cameras in its folder POI (not with `cameras=False`) and asks `server`; Garmin's map server
    offers `offered` (by default one map). Gives the window (win), its session (s), the
    navigator (device), its folder POI (folder), the server and the questions asked (asked).
    Nothing but the navigator is detected, and no account is asked."""
    from gi.repository import Gtk

    from openexpress import i18n, maps, service
    from openexpress.connect import GarminClient
    from openexpress.gui import detection, window_tasks
    from openexpress.gui.app import MainWindow
    from openexpress.settings import Settings

    for name in ("_start", "_want_account", "_show_device_picture", "_check_updates_quietly",
                 "_check_maps_quietly", "_load_app_icons", "_fetch_account", "_on_mount_added",
                 "_on_mount_removed", "_remember_geometry"):
        monkeypatch.setattr(MainWindow, name, lambda self, *a, **kw: None)
    monkeypatch.setattr(MainWindow, "_poll_usb", lambda self, clock=None: True)
    monkeypatch.setattr(MainWindow, "_background_enabled", lambda self: False)
    plugged, asked, windows = {}, [], []
    monkeypatch.setattr(detection, "detect_devices", lambda current_uri=None: plugged["now"])
    real_confirm = window_tasks.confirm

    def confirm(parent, name, heading, body, *answers, **kw):
        dialog = real_confirm(parent, name, heading, body, *answers, **kw)
        asked.append(dialog)
        return dialog

    in_the_window("confirm", confirm)
    settings = Gtk.Settings.get_default()
    settings.set_property("gtk-enable-animations", False)

    def make(server, language="en", cameras=True, offered=(OFFERED,)):
        if cameras:
            xml_with(device_root, CAMERAS)
        monkeypatch.setattr(maps, "check", lambda client, device, ask=None, country=None:
                            maps.read_maps({"maps": list(offered)}))
        device = camera_navigator(device_root)
        device.free = 10**9  # not this computer's, which changes while the tests run
        device.device_uri = "mtp://made-up-navigator/"
        device.usb = types.SimpleNamespace(bus=1, address=7, for_testing=False)
        s = service.DeviceSession(device, service.read_device(device, found_now=True),
                                  Settings(), GarminClient(Settings(), session=server))
        i18n.setup(language)
        program_style()
        win = MainWindow(None)
        windows.append(win)
        win.set_default_size(1000, 900)
        win.present()
        plugged["now"] = s
        win.refresh_device()
        wait(lambda: win.session is s and not win.busy, "the navigator opened")
        return types.SimpleNamespace(win=win, s=s, device=device, folder=device_root / "POI",
                                     server=server, asked=asked)

    try:
        yield make
    finally:
        for win in windows:
            win.destroy()
        settings.reset_property("gtk-enable-animations")
        i18n.setup("en")


def _put(folder, files: dict) -> None:
    folder.mkdir(exist_ok=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)


def maps_page(r):
    """The Maps page chosen and read as the window reads it."""
    sec = r.win.sections["maps"]
    r.win.select_section("maps")
    wait(lambda: sec.loaded and not r.win.busy
         and sec.stack.get_visible_child_name() == "content", "the page Maps")
    return sec


def said(sec) -> dict:
    """What the page says: under the title of each group, its rows as (title, subtitle)."""
    from gi.repository import Adw

    return {group.get_title(): [(row.get_title(), row.get_subtitle())
                                for row in descendants(group) if isinstance(row, Adw.ActionRow)]
            for group in sec.groups}


def buttons(sec, title: str) -> list[str]:
    """The words of the buttons in the group `title` of the page, its heading's too."""
    from gi.repository import Gtk

    (group,) = [g for g in sec.groups if g.get_title() == title]
    return [w.get_label() or w.get_tooltip_text() for w in descendants(group)
            if isinstance(w, Gtk.Button) and (w.get_label() or w.get_tooltip_text())]


def _update_with_the_engine(r, **which) -> None:
    """An update as the command does it, before the page is read."""
    s = r.s
    found = sc.subscriptions(s.client.safety_camera_updates(s.device.unit_id))
    plan = sc.planned(found, sc.listed(s.storage, s.device, found), s.device.unit_id, **which)
    sc.update(s.storage, s.device, plan.regions, http=s.client.http,
              activate=lambda region: s.client.activate_safety_cameras(
                  s.device.unit_id, region.subscription, region.number))


# --- the group as it is read ----------------------------------------------------------------------


def test_the_group_names_each_subscription_with_its_regions_under_the_maps(opened):
    r = opened(three_regions())
    _put(r.folder, BEFORE)
    sec = maps_page(r)
    assert list(said(sec)) == ["On the Device", "Safety Cameras", "Available"]
    assert said(sec)["Safety Cameras"] == [
        ("Made-up Cameras", "2 regions to update\u00a0· 1.2\u00a0kB\u00a0· 1 region left out"),
        ("Region 1", "1.2\u00a0kB\u00a0· update available"),
        ("Region 2", "45\u00a0B\u00a0· update available"),
        ("Region 3", "400\u00a0B\u00a0· marked to reinstall; left out"),
    ]
    assert r.server.asked == ["list"]


def test_the_group_is_marked_experimental_as_the_courses_page_is(opened):
    from gi.repository import Gtk

    r = opened(three_regions())
    sec = maps_page(r)
    (group,) = [g for g in sec.groups if g.get_title() == "Safety Cameras"]
    (chip,) = [w for w in descendants(group)
               if isinstance(w, Gtk.Label) and w.has_css_class("oe-chip")]
    assert (chip.get_label(), chip.has_css_class("dimmed")) == ("Experimental", True)


def test_the_subscription_is_closed_until_a_region_needs_the_user(opened):
    from gi.repository import Adw

    r = opened(three_regions())
    sec = maps_page(r)
    (row,) = [w for w in descendants(sec.stack) if isinstance(w, Adw.ExpanderRow)]
    assert not row.get_expanded()


def test_the_group_in_polish(opened):
    r = opened(three_regions(), language="pl")
    sec = maps_page(r)
    assert said(sec)["Fotoradary"][:2] == [
        ("Made-up Cameras",
         "2 regiony do aktualizacji\u00a0· 1,2\u00a0kB\u00a0· 1 region pominięty"),
        ("Region 1", "1,2\u00a0kB\u00a0· dostępna aktualizacja"),
    ]


def test_every_region_up_to_date_is_said_in_one_line(opened):
    r = opened(CameraServer(region(2, SOUTH), region(3, WEST, reinstall=True)))
    _put(r.folder, BEFORE)
    _update_with_the_engine(r)
    sec = maps_page(r)
    assert said(sec)["Safety Cameras"][:2] == [
        ("Made-up Cameras", "Up to date\u00a0· 1 region left out"),
        ("Region 2", "45\u00a0B\u00a0· up to date"),
    ]


def test_an_update_that_was_cut_is_said_with_the_region_that_waits(opened):
    from gi.repository import Adw

    r = opened(three_regions())
    _put(r.folder, BEFORE)
    r.device.breaks.add("write 006-D9002-00.unl")
    with pytest.raises(sc.RegionNotWritten):
        _update_with_the_engine(r)
    sec = maps_page(r)
    assert said(sec)["Safety Cameras"][:3] == [
        ("Made-up Cameras", "Update interrupted\u00a0· 1 region waits to be written"),
        ("Region 1", "1.2\u00a0kB\u00a0· update available"),
        ("Region 2", "45\u00a0B\u00a0· activated, waits to be written"),
    ]
    (row,) = [w for w in descendants(sec.stack) if isinstance(w, Adw.ExpanderRow)]
    assert row.get_expanded()


def test_an_activation_with_an_unknown_outcome_gives_the_command_to_copy_and_no_button(opened):
    from gi.repository import Adw

    server = three_regions()
    server.activations[2] = requests.ConnectionError("made-up: no answer")
    r = opened(server)
    _put(r.folder, BEFORE)
    with pytest.raises(sc.SafetyCameraError):
        _update_with_the_engine(r)
    sec = maps_page(r)
    command = "openexpress safety-cameras update --activate-again 2"
    summary = ("1 region to update\u00a0· 1.2\u00a0kB\u00a0· 1 region needs attention"
               "\u00a0· 1 region left out")
    # A row's subtitle is markup.
    why = ("45\u00a0B\u00a0· activation sent before, outcome not known; left out\n"
           "Garmin&apos;s server may have counted this activation. To send it again, run this "
           "command in a terminal:")
    assert said(sec)["Safety Cameras"] == [
        ("Made-up Cameras", summary),
        ("Region 1", "1.2\u00a0kB\u00a0· update available"),
        ("Region 2", why),
        (f"<tt>{command}</tt>", ""),
        ("Region 3", "400\u00a0B\u00a0· marked to reinstall; left out"),
    ]
    (row,) = [w for w in descendants(sec.stack) if isinstance(w, Adw.ExpanderRow)]
    assert row.get_expanded()
    assert buttons(sec, "Safety Cameras") == ["Copy Command"]
    toasts = []
    r.win.toast = toasts.append
    (copy,) = [w for w in descendants(row) if w.get_tooltip_text() == "Copy Command"]
    copy.emit("clicked")
    assert toasts == ["Command copied"]
    assert server.asked.count("activate 2") == 1


def test_the_command_to_copy_is_the_flatpak_s_in_the_flatpak(monkeypatch):
    from openexpress import paths
    from openexpress.gui.safety_cameras_group import activate_again_command

    monkeypatch.setattr(paths, "in_flatpak", lambda: True)
    assert activate_again_command(4) == (
        "flatpak run io.github.tomaszbojanowski.OpenExpress safety-cameras update "
        "--activate-again 4")


# --- what leaves the Maps page as it was ----------------------------------------------------------


def _out_of_reach(method, kw):
    raise requests.ConnectionError("made-up: out of reach")


@pytest.mark.parametrize("answer", [
    lambda method, kw: response(503, b""),
    _out_of_reach,
    lambda method, kw: response(body={"SafetyCameraUpdateDetails": [{"Name": "no regions"}]}),
], ids=["refused", "no-answer", "not-a-list"])
def test_a_list_that_cannot_be_read_is_said_in_the_group_and_the_maps_stay(opened, answer):
    server = three_regions()
    server.handlers["/products/updates/"] = answer
    r = opened(server)
    sec = maps_page(r)
    assert list(said(sec)) == ["On the Device", "Safety Cameras", "Available"]
    ((title, why),) = said(sec)["Safety Cameras"]
    assert title == "Safety Camera Subscriptions"
    assert why.startswith("Could not check\nSafety camera check")
    assert said(sec)["Available"] == [("Made-up Map", said(sec)["Available"][0][1])]
    assert buttons(sec, "Available") == ["Install"]


def _whole(sec) -> tuple:
    """All the page says and offers."""
    from gi.repository import Gtk

    return said(sec), [w.get_label() or w.get_tooltip_text() for w in descendants(sec.stack)
                       if isinstance(w, Gtk.Button)]


def test_without_a_subscription_the_page_is_as_for_a_device_that_takes_no_safety_cameras(opened):
    as_without = _whole(maps_page(opened(three_regions(), cameras=False)))
    r = opened(CameraServer())
    assert _whole(maps_page(r)) == as_without
    assert list(as_without[0]) == ["On the Device", "Available"]
    assert r.server.asked == ["list"]


def test_a_device_that_takes_no_safety_cameras_is_not_asked_and_has_no_group(opened):
    r = opened(three_regions(), cameras=False)
    sec = maps_page(r)
    assert list(said(sec)) == ["On the Device", "Available"]
    assert r.server.asked == []


@pytest.mark.parametrize("offered, title", [((), "No Maps Available")])
def test_the_group_is_there_when_garmin_offers_no_map(opened, offered, title):
    from gi.repository import Gtk

    r = opened(three_regions(), offered=offered)
    sec = maps_page(r)
    assert title in [w.get_label() for w in descendants(sec.stack) if isinstance(w, Gtk.Label)]
    assert [name for name in said(sec) if name] == ["Safety Cameras"]


def test_the_group_is_there_when_map_updates_are_not_supported(opened, monkeypatch):
    from openexpress import maps

    r = opened(three_regions())

    def not_supported(client, device, ask=None, country=None):
        raise maps.MapsNotSupported("made-up: served another way")

    monkeypatch.setattr(maps, "check", not_supported)
    sec = maps_page(r)
    assert [name for name in said(sec) if name] == ["Safety Cameras"]
    assert said(sec)["Safety Cameras"][0][0] == "Made-up Cameras"


def test_check_again_reads_the_list_anew(opened):
    from gi.repository import Gtk

    r = opened(three_regions())
    sec = maps_page(r)
    (again,) = [w for w in descendants(sec.stack)
                if isinstance(w, Gtk.Button) and w.get_label() == "Check Again"]
    again.emit("clicked")
    wait(lambda: r.server.asked == ["list", "list"] and not r.win.busy, "the list asked again")
