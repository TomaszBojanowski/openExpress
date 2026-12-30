"""The group Safety Cameras of the Maps page as the user comes to it: the real window with a
made-up navigator in a folder open (fakes.camera_navigator) and a made-up server of Garmin's
(fakes.CameraServer). Every name, part number, size, address and file is made up."""

import threading
import types
from collections import Counter
from datetime import timedelta

import pytest
import requests
from fakes import (
    CAMERA_LICENSE,
    CAMERAS,
    CameraServer,
    answer_dialog,
    background_ended,
    camera_navigator,
    descendants,
    iterate,
    map_entry,
    program_style,
    response,
    wait,
    xml_with,
)
from fakes import camera_files as written
from fakes import camera_region as region

from openexpress import paths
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
    Nothing but the navigator is detected, and no account is asked. The test ends once the
    work its windows left in the background is over (background_ended)."""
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
    before = set(threading.enumerate())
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
        try:
            background_ended(before)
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


def files(folder) -> dict:
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir()) if p.is_file()}


def click(sec, words: str):
    """The button `words` of the group Safety Cameras clicked, as it can be now; gives it."""
    from gi.repository import Gtk

    (group,) = [g for g in sec.groups if g.get_title() in ("Safety Cameras", "Fotoradary")]
    (button,) = [w for w in descendants(group)
                 if isinstance(w, Gtk.Button) and w.get_label() == words]
    assert button.get_sensitive()
    button.emit("clicked")
    return button


def told(r):
    """The message over the window now (heading, words), closed; None: none is shown."""
    dialog = r.win.get_visible_dialog()
    if dialog is None:
        return None
    said_now = dialog.get_heading(), dialog.get_body()
    answer_dialog(dialog, dialog.get_close_response())
    dialog.force_close()
    wait(lambda: r.win.get_visible_dialog() is not dialog, "the message closed")
    return said_now


def activations(server) -> Counter:
    return Counter(asked for asked in server.asked if asked.startswith("activate"))


def _update_with_the_engine(r, **which) -> None:
    """An update as the command does it, before the page is read."""
    s = r.s
    found = sc.subscriptions(s.client.safety_camera_updates(s.device.unit_id))
    plan = sc.planned(found, sc.listed(s.storage, s.device, found), s.device.unit_id, **which)
    sc.update(s.storage, s.device, plan.regions, http=s.client.http,
              activate=lambda region: s.client.activate_safety_cameras(
                  s.device.unit_id, region.subscription, region.number))


# --- the windows of these tests leave nothing behind ----------------------------------------------


@pytest.fixture
def answers():
    """The answers of the work a test left in the background, checked once its window is gone
    (asked for before `opened`, so ended after it)."""
    got = []
    yield got
    assert got == ["counted"]


def test_work_left_in_the_background_is_over_before_the_window_goes(answers, opened):
    """An answer that came in a later test would start work of its own there, on this window."""
    import time

    r = opened(three_regions())
    r.win.in_background(lambda: time.sleep(0.3), lambda _result: answers.append("counted"))


def test_the_window_closed_while_the_page_is_read_leaves_no_thread_and_asks_nothing_more(opened):
    """The page is read by a task that lets the window close. Its thread ends with the answer
    it waits for, which Garmin's server gives within its time limit, and nothing follows."""
    server = three_regions()
    r = opened(server)
    _put(r.folder, BEFORE)
    reached, go_on = threading.Event(), threading.Event()
    server.handlers["/products/updates/"] = lambda method, kw: (
        reached.set(), go_on.wait(15), server._list(method, kw))[2]
    before = set(threading.enumerate())
    r.win.select_section("maps")
    wait(reached.is_set, "the list asked for")
    reading = set(threading.enumerate()) - before
    try:
        assert len(reading) == 1 and r.win.busy
        r.win.close()
        assert r.win._closed and not r.win.get_visible()
    finally:
        go_on.set()
    wait(lambda: not any(t.is_alive() for t in reading), "the end of the reading")
    iterate(0.2)
    assert not set(threading.enumerate()) - before
    assert r.server.asked == ["list"] and files(r.folder) == BEFORE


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


def test_an_activation_with_an_unknown_outcome_gives_the_command_to_copy_not_a_button(opened):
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
    # A row's subtitle is markup. A word joiner follows each hyphen of an option, which keeps
    # the option on one line.
    why = ("45\u00a0B\u00a0· activation sent before, outcome not known; left out\n"
           "Garmin&apos;s server may have counted this activation. To send it again, run the "
           "command below in a terminal. On its own it only shows what it would do: add "
           "-\u2060-\u2060apply and -\u2060-\u2060accept-\u2060license to send the activation.")
    assert said(sec)["Safety Cameras"] == [
        ("Made-up Cameras", summary),
        ("Region 1", "1.2\u00a0kB\u00a0· update available"),
        ("Region 2", why),
        (f"<tt>{command}</tt>", ""),
        ("Region 3", "400\u00a0B\u00a0· marked to reinstall; left out"),
        ("Copies of the Previous Files",
         "1 copy on this computer\u00a0· newest: 2026-10-21 12:00"),
    ]
    (row,) = [w for w in descendants(sec.stack) if isinstance(w, Adw.ExpanderRow)]
    assert row.get_expanded()
    assert buttons(sec, "Safety Cameras") == ["Update", "Copy Command", "Restore…"]
    toasts, copied = [], []
    r.win.toast = toasts.append
    r.win.get_clipboard = lambda: types.SimpleNamespace(set=copied.append)
    (copy,) = [w for w in descendants(row) if w.get_tooltip_text() == "Copy Command"]
    copy.emit("clicked")
    assert copied == [command] and toasts == ["Command copied"]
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
    assert str(r.s.device.unit_id) not in why and "Units/" not in why  # the request names the device
    assert said(sec)["Available"] == [("Made-up Map", said(sec)["Available"][0][1])]
    assert buttons(sec, "Available") == ["Install"]


NOT_UNDERSTOOD = ("serwer Garmina odpowiedział w\u00a0sposób, którego openExpress nie rozumie; "
                  "spróbuj ponownie później")


@pytest.mark.parametrize("answer, why", [
    (lambda method, kw: response(503, b""), "błąd serwera (HTTP 503)"),
    (_out_of_reach, "błąd sieci (brak połączenia)"),
    (lambda method, kw: response(body={"SafetyCameraUpdateDetails": [{"Name": "no regions"}]}),
     NOT_UNDERSTOOD),
], ids=["refused", "no-answer", "not-a-list"])
def test_a_list_that_cannot_be_read_is_said_in_polish_all_of_it(opened, answer, why):
    server = three_regions()
    server.handlers["/products/updates/"] = answer
    r = opened(server, language="pl")
    assert said(maps_page(r))["Fotoradary"] == [
        ("Subskrypcje fotoradarów", f"Nie udało się sprawdzić\nSprawdzanie fotoradarów: {why}")]


@pytest.mark.parametrize("name", ["copy.json", "state.json"])
def test_a_damaged_record_of_an_update_is_said_in_the_group_and_nothing_can_be_updated(
        opened, name):
    r = opened(three_regions())
    _put(r.folder, BEFORE)
    _update_with_the_engine(r)
    (run,) = sc.Run.all(r.s.device.unit_id)
    (run.where / name).write_text("{")
    sec = maps_page(r)
    assert list(said(sec)) == ["On the Device", "Safety Cameras", "Available"]
    where = (f"{paths.shown_path(run.where.parents[2])}/&lt;this device&apos;s Unit ID&gt;/"
             f"safety-cameras/{run.where.name}/{name}")  # a row's subtitle is markup
    assert said(sec)["Safety Cameras"] == [("Safety Camera Subscriptions", (
        f"Could not check\n{where}, the record of an earlier safety camera update, is damaged. "
        "Fix it or move it away; until then openExpress updates and restores no safety cameras "
        "on this device."))]
    assert str(r.s.device.unit_id) not in where
    assert buttons(sec, "Safety Cameras") == []
    assert buttons(sec, "Available") == ["Install"]
    assert (run.where / name).read_text() == "{"
    assert activations(r.server) == {"activate 2": 1}  # the engine's, before


def test_a_damaged_record_in_polish(opened):
    r = opened(three_regions(), language="pl")
    _put(r.folder, BEFORE)
    _update_with_the_engine(r)
    (run,) = sc.Run.all(r.s.device.unit_id)
    (run.where / "state.json").write_text("{")
    ((_title, why),) = said(maps_page(r))["Fotoradary"]
    where = (f"{paths.shown_path(run.where.parents[2])}/&lt;Unit ID tego urządzenia&gt;/"
             f"safety-cameras/{run.where.name}/state.json")
    assert why == (
        f"Nie udało się sprawdzić\nPlik {where}, zapis "
        "wcześniejszej aktualizacji fotoradarów, jest uszkodzony. Napraw go albo przenieś "
        "w\u00a0inne miejsce; do tego czasu openExpress nie aktualizuje ani nie przywraca "
        "fotoradarów na tym urządzeniu.")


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


def test_the_group_is_there_when_garmin_offers_no_map(opened):
    from gi.repository import Gtk

    r = opened(three_regions(), offered=())
    sec = maps_page(r)
    assert "No Maps Available" in [w.get_label() for w in descendants(sec.stack)
                                   if isinstance(w, Gtk.Label)]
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


def test_check_again_reads_the_list_anew_on_a_device_that_hides_folders_too(opened, in_the_window):
    """A car navigator hides folders, so Check Again reads them first and then the page, quietly
    (hidden_reading). That quiet reading asks for the list again: Check Again asks for all."""
    from gi.repository import Gtk

    r = opened(three_regions())
    sec = maps_page(r)

    def read_again(win) -> bool:  # as hidden_reading does once the folders are read
        sec.read_quietly = True
        try:
            win.load_section("maps", force=True)
        finally:
            sec.read_quietly = False
        return True

    in_the_window("read_again", read_again)
    (again,) = [w for w in descendants(sec.stack)
                if isinstance(w, Gtk.Button) and w.get_label() == "Check Again"]
    again.emit("clicked")
    wait(lambda: r.server.asked == ["list", "list"] and not r.win.busy, "the list asked again")
    # The next quiet reading, of the connection's own, asks nothing.
    sec.read_quietly = True
    try:
        r.win.load_section("maps", force=True)
    finally:
        sec.read_quietly = False
    wait(lambda: not r.win.busy, "the quiet reading")
    assert r.server.asked == ["list", "list"]


# --- Update ---------------------------------------------------------------------------------------

QUESTION = (
    "This is an experimental feature. It has been tried on one car navigator model so far.\n\n"
    "{}\n\n"
    "openExpress first copies the current files to this computer.")
FIRST = ("The first update takes one region, the smallest: region 2, 45\u00a0B. Check on the "
         "device that it works, then update the rest.")
WARNING = ("An activation on Garmin's server cannot be undone. Do not unplug the device until "
           "the update has finished.")
UPDATED = ("Safety Cameras Updated", "Unplug the device and check that its safety cameras work.")


def _below(dialog) -> list:
    """What the question shows under its words: each link as (words, address), each line."""
    from gi.repository import Gtk

    return [(w.get_label(), w.get_uri()) if isinstance(w, Gtk.LinkButton) else w.get_label()
            for w in descendants(dialog.get_extra_child())
            if isinstance(w, Gtk.LinkButton)
            or (isinstance(w, Gtk.Label) and not isinstance(w.get_parent(), Gtk.LinkButton))]


def _answer(dialog, response: str) -> None:
    """The dialog answered as a click answers it, and gone as after a click."""
    answer_dialog(dialog, response)
    dialog.force_close()


def _answered(r, response: str) -> None:
    """The question open answered as a click answers it, to the end of what it starts."""
    _answer(r.asked[-1], response)
    wait(lambda: not r.win.busy, "the end of the task")


def test_the_first_update_asks_then_takes_the_smallest_region(opened):
    r = opened(three_regions())
    _put(r.folder, BEFORE)
    sec = maps_page(r)
    assert buttons(sec, "Safety Cameras") == ["Update"]
    click(sec, "Update")
    (question,) = r.asked
    assert (question.get_heading(), question.get_body()) == (
        "Update Safety Cameras?", QUESTION.format(FIRST))
    assert _below(question) == [("License Agreement (EULA)", CAMERA_LICENSE), WARNING]
    assert question.get_response_label("ok") == "Accept and Update"
    assert question.get_default_response() is None  # Enter cancels
    assert r.server.asked == ["list"]
    _answered(r, "ok")
    wait(lambda: r.server.asked[-1] == "list" and sec.loaded, "the page read anew")
    assert told(r) == UPDATED
    assert r.server.asked == ["list", "get 006-D9002-00", "activate 2", "list"]
    assert files(r.folder) == BEFORE | written(2, SOUTH)
    assert said(sec)["Safety Cameras"][:3] == [
        ("Made-up Cameras", "1 region to update\u00a0· 1.2\u00a0kB\u00a0· 1 region left out"),
        ("Region 1", "1.2\u00a0kB\u00a0· update available"),
        ("Region 2", "45\u00a0B\u00a0· up to date"),
    ]


@pytest.mark.parametrize("response", ["cancel", "close"])
def test_without_accept_and_update_the_server_is_asked_nothing_more(opened, response):
    r = opened(three_regions())
    _put(r.folder, BEFORE)
    click(maps_page(r), "Update")
    if response == "close":
        r.asked[-1].close()  # as Escape closes it
    else:
        _answer(r.asked[-1], "cancel")
    wait(lambda: r.win.get_visible_dialog() is None, "the question closed")
    assert not r.win.busy
    assert (r.server.asked, files(r.folder)) == (["list"], BEFORE)


def test_a_later_update_takes_every_region_left_each_activated_once(opened):
    r = opened(CameraServer(region(1, NORTH), region(2, SOUTH), region(4, WEST)))
    _put(r.folder, BEFORE)
    _update_with_the_engine(r)
    sec = maps_page(r)
    click(sec, "Update")
    assert r.asked[-1].get_body() == QUESTION.format("2 regions will be updated, 1.6\u00a0kB.")
    _answered(r, "ok")
    wait(lambda: r.server.asked[-1] == "list" and sec.loaded, "the page read anew")
    assert told(r) == UPDATED
    assert activations(r.server) == {"activate 1": 1, "activate 2": 1, "activate 4": 1}
    assert files(r.folder) == (BEFORE | written(1, NORTH) | written(2, SOUTH)
                               | written(4, WEST))
    assert said(sec)["Safety Cameras"][0] == ("Made-up Cameras", "Up to date")
    assert buttons(sec, "Safety Cameras") == ["Restore…"]


def test_the_question_in_polish(opened):
    r = opened(three_regions(), language="pl")
    click(maps_page(r), "Zaktualizuj")
    question = r.asked[-1]
    assert question.get_heading() == "Zaktualizować fotoradary?"
    assert question.get_body() == (
        "To funkcja eksperymentalna. Dotąd sprawdzono ją na jednym modelu nawigacji "
        "samochodowej.\n\n"
        "Pierwsza aktualizacja obejmuje jeden region, najmniejszy: region 2, 45\u00a0B. Sprawdź "
        "na urządzeniu, czy działa, a\u00a0potem zaktualizuj pozostałe.\n\n"
        "openExpress najpierw kopiuje obecne pliki na ten komputer.")
    assert _below(question)[-1] == (
        "Aktywacji na serwerze Garmina nie da się cofnąć. Nie odłączaj urządzenia, dopóki "
        "aktualizacja się nie skończy.")
    assert question.get_response_label("ok") == "Zaakceptuj i\u00a0zaktualizuj"


def test_a_subscription_without_a_license_is_updated_without_accepting_one(opened):
    server = three_regions()
    server.subscriptions[0]["EulaUrl"] = ""
    r = opened(server)
    click(maps_page(r), "Update")
    assert _below(r.asked[-1]) == [WARNING]
    assert r.asked[-1].get_response_label("ok") == "Update"


def test_a_license_that_is_no_web_address_is_shown_as_text_not_as_a_link(opened):
    server = three_regions()
    server.subscriptions[0]["EulaUrl"] = "file:///made-up/license"
    r = opened(server)
    click(maps_page(r), "Update")
    assert _below(r.asked[-1]) == ["License: file:///made-up/license", WARNING]


def test_while_an_update_runs_update_cannot_be_chosen_and_the_window_does_not_close(opened):
    """One click is one activation of a region at most: the button is not there to click while
    its update runs, no question is asked meanwhile, and the window stays open until the files
    are written, as during any write to the device."""
    server = three_regions()
    r = opened(server)
    _put(r.folder, BEFORE)
    reached, go_on = threading.Event(), threading.Event()
    server.before_activation = lambda: (reached.set(), go_on.wait(15))
    sec = maps_page(r)
    button = click(sec, "Update")
    _answer(r.asked[-1], "ok")
    wait(reached.is_set, "the activation")
    try:
        # The words come to the window after it has drawn, which takes long on a busy computer.
        wait(lambda: r.win.progress_label.get_text() == "Activating region 2\u00a0· 1 of 1",
             "the words of the activation")
        assert r.win.busy and not button.get_sensitive()
        # The third of the five steps of one region: the bar is not full before the last.
        assert r.win.progress_bar.get_fraction() == pytest.approx(0.4)
        toasts = []
        r.win.toast = toasts.append
        button.emit("clicked")  # whatever reaches its handler meanwhile
        assert len(r.asked) == 1 and toasts == ["Another operation is in progress"]
        r.win.close()
        assert r.win.get_visible() and not r.win._closed
        assert r.win._close_dialog.get_heading() == "Operation in Progress"
        _answer(r.win._close_dialog, "ok")
    finally:
        go_on.set()
    wait(lambda: not r.win.busy and r.server.asked[-1] == "list", "the end of the update")
    assert told(r) == UPDATED
    assert activations(server) == {"activate 2": 1}
    assert files(r.folder) == BEFORE | written(2, SOUTH)


def test_an_update_is_a_task_that_writes_to_the_device(opened):
    r = opened(three_regions())
    _put(r.folder, BEFORE)
    tasks = []
    run_task = r.win.run_task
    r.win.run_task = lambda title, fn, *a, **kw: (tasks.append((title, fn)),
                                                 run_task(title, fn, *a, **kw))
    click(maps_page(r), "Update")
    _answered(r, "ok")
    ((title, work),) = [task for task in tasks if task[0] == "Updating Safety Cameras…"]
    assert work.writes_to_device and not getattr(work, "lets_the_window_close", False)


# --- an update that fails -------------------------------------------------------------------------


def _errors(r) -> list:
    """The errors the window shows from now on, noted instead: (heading, words)."""
    shown = []
    r.win.error = lambda title, text, private=False: shown.append((title, text))
    return shown


def test_a_write_that_is_cut_says_what_the_window_can_do_and_the_page_offers_to_finish(opened):
    r = opened(three_regions())
    _put(r.folder, BEFORE)
    errors = _errors(r)
    r.device.breaks.add("write 006-D9002-00.unl")
    sec = maps_page(r)
    click(sec, "Update")
    _answered(r, "ok")
    wait(lambda: r.server.asked[-1] == "list" and sec.loaded, "the page read anew")
    assert errors == [("Safety Cameras Not Updated", (
        "Region 2 could not be written (the made-up connection broke). Its files on the device "
        "may be incomplete. Finish the update to write them without another activation, or "
        "restore the previous files."))]
    assert told(r) is None
    assert said(sec)["Safety Cameras"][0] == (
        "Made-up Cameras", "Update interrupted\u00a0· 1 region waits to be written")
    assert buttons(sec, "Safety Cameras") == ["Finish Update", "Restore…"]


def test_finish_update_writes_the_region_without_a_question_or_another_activation(opened):
    r = opened(three_regions())
    _put(r.folder, BEFORE)
    r.device.breaks.add("write 006-D9002-00.unl")
    with pytest.raises(sc.RegionNotWritten):
        _update_with_the_engine(r)
    sec = maps_page(r)
    click(sec, "Finish Update")
    wait(lambda: not r.win.busy and r.server.asked[-1] == "list" and sec.loaded,
         "the page read anew")
    assert r.asked == []
    assert told(r) == UPDATED
    assert activations(r.server) == {"activate 2": 1}
    assert files(r.folder) == BEFORE | written(2, SOUTH)
    assert buttons(sec, "Safety Cameras") == ["Update", "Restore…"]


def test_finish_update_cut_again_leaves_the_region_waiting(opened):
    r = opened(three_regions())
    _put(r.folder, BEFORE)
    r.device.breaks.add("write 006-D9002-00.unl")
    with pytest.raises(sc.RegionNotWritten):
        _update_with_the_engine(r)
    errors = _errors(r)
    r.device.breaks.add("write 006-D9002-00.gma")
    sec = maps_page(r)
    click(sec, "Finish Update")
    wait(lambda: errors and not r.win.busy and sec.loaded, "the error")
    assert errors[0][1].startswith("Region 2 could not be written (the made-up connection")
    assert buttons(sec, "Safety Cameras") == ["Finish Update", "Restore…"]
    assert activations(r.server) == {"activate 2": 1}


def test_an_activation_garmin_refuses_is_said_in_the_engine_s_words_and_writes_nothing(opened):
    server = three_regions()
    server.activations[2] = 403
    r = opened(server)
    _put(r.folder, BEFORE)
    errors = _errors(r)
    sec = maps_page(r)
    click(sec, "Update")
    _answered(r, "ok")
    wait(lambda: errors and sec.loaded, "the error")
    assert errors == [("Safety Cameras Not Updated", (
        "Garmin's server refused to activate region 2 (HTTP 403). Nothing of it was written to "
        "the device."))]
    assert files(r.folder) == BEFORE
    assert activations(server) == {"activate 2": 1}
    assert buttons(sec, "Safety Cameras") == ["Update"]


@pytest.mark.parametrize("answer", [requests.ConnectionError("made-up: no answer"), 503],
                         ids=["no-answer", "server-error"])
def test_an_activation_without_an_answer_is_not_sent_again_by_the_next_update(opened, answer):
    server = three_regions()
    server.activations[2] = answer
    r = opened(server)
    _put(r.folder, BEFORE)
    errors = _errors(r)
    sec = maps_page(r)
    click(sec, "Update")
    _answered(r, "ok")
    wait(lambda: errors and sec.loaded and not r.win.busy, "the error")
    assert "it is not known whether Garmin's server counted it" in errors[0][1]
    assert said(sec)["Safety Cameras"][0][1].startswith(
        "1 region to update\u00a0· 1.2\u00a0kB\u00a0· 1 region needs attention")
    click(sec, "Update")  # the first on this device still: the smallest of those left
    assert "region 1, 1.2\u00a0kB" in r.asked[-1].get_body()
    _answered(r, "ok")
    wait(lambda: r.server.asked[-1] == "list" and sec.loaded, "the page read anew")
    assert activations(server) == {"activate 2": 1, "activate 1": 1}


# --- Restore… -------------------------------------------------------------------------------------

RESTORE = (
    "The files of the regions updated since the chosen copy are written back as they were then. "
    "Activations on Garmin's server stay, and updating a restored region again takes another "
    "activation. It is not known yet whether the old files still work after an activation.")
COPIES = ["2026-10-21 13:00\u00a0· before the update of 2 regions",
          "2026-10-21 12:00\u00a0· before the update of 1 region"]
TWICE = BEFORE | written(1, NORTH) | written(2, SOUTH) | written(4, WEST)


@pytest.fixture
def twice(opened, clock):
    """The navigator after two updates an hour apart, as the command does them: of region 2,
    then of regions 4 and 1. This computer has two copies of its folder."""
    r = opened(CameraServer(region(1, NORTH), region(2, SOUTH), region(4, WEST)))
    _put(r.folder, BEFORE)
    _update_with_the_engine(r)
    clock.current += timedelta(hours=1)
    _update_with_the_engine(r, everything=True)
    assert files(r.folder) == TWICE
    r.toasts = []
    r.win.toast = r.toasts.append
    return r


def _copies(dialog) -> list:
    """The copies the question offers: (words, whether chosen), and the buttons that choose."""
    from gi.repository import Adw, Gtk

    rows = [w for w in descendants(dialog.get_extra_child()) if isinstance(w, Adw.ActionRow)]
    checks = [next(w for w in descendants(row) if isinstance(w, Gtk.CheckButton))
              for row in rows]
    return [(row.get_title(), check.get_active())
            for row, check in zip(rows, checks, strict=True)], checks


def _restored(r, sec) -> None:
    """The question answered Restore, to the end of the task and of the page read anew."""
    asked = len(r.server.asked)
    _answered(r, "ok")
    wait(lambda: len(r.server.asked) > asked and sec.loaded and not r.win.busy,
         "the page read anew")


def test_the_copies_on_this_computer_have_a_row_with_restore(twice):
    sec = maps_page(twice)
    assert said(sec)["Safety Cameras"][-1] == (
        "Copies of the Previous Files",
        "2 copies on this computer\u00a0· newest: 2026-10-21 13:00")
    assert buttons(sec, "Safety Cameras") == ["Restore…"]


def test_restore_asks_which_copy_and_takes_the_newest_unless_another_is_chosen(twice):
    r = twice
    sec = maps_page(r)
    click(sec, "Restore…")
    (question,) = r.asked
    assert (question.get_heading(), question.get_body()) == (
        "Restore Safety Camera Files?", RESTORE)
    assert _copies(question)[0] == [(COPIES[0], True), (COPIES[1], False)]
    assert question.get_response_label("ok") == "Restore"
    assert question.get_default_response() is None  # Enter cancels
    asked = list(r.server.asked)
    _restored(r, sec)
    assert files(r.folder) == BEFORE | written(2, SOUTH)
    assert r.toasts == ["Previous safety camera files restored"]
    assert r.server.asked == [*asked, "list"]  # only the page read anew
    assert said(sec)["Safety Cameras"][0] == (
        "Made-up Cameras", "2 regions to update\u00a0· 1.6\u00a0kB")


def test_an_older_copy_chosen_gives_the_folder_as_it_was_before_its_update(twice):
    r = twice
    _put(r.folder, {"Mine.gpi": b"added by the user after the updates"})
    sec = maps_page(r)
    click(sec, "Restore…")
    choices, checks = _copies(r.asked[-1])
    checks[1].set_active(True)
    assert _copies(r.asked[-1])[0] == [(COPIES[0], False), (COPIES[1], True)]
    _restored(r, sec)
    assert files(r.folder) == BEFORE | {"Mine.gpi": b"added by the user after the updates"}
    assert said(sec)["Safety Cameras"][0] == (
        "Made-up Cameras", "3 regions to update\u00a0· 1.6\u00a0kB")


@pytest.mark.parametrize("response", ["cancel", "close"])
def test_restore_not_confirmed_changes_nothing(twice, response):
    r = twice
    click(maps_page(r), "Restore…")
    if response == "close":
        r.asked[-1].close()  # as Escape closes it
    else:
        _answer(r.asked[-1], "cancel")
    wait(lambda: r.win.get_visible_dialog() is None, "the question closed")
    assert not r.win.busy and files(r.folder) == TWICE


def test_one_copy_is_offered_alone_and_chosen(opened):
    r = opened(three_regions())
    _put(r.folder, BEFORE)
    _update_with_the_engine(r)
    sec = maps_page(r)
    assert said(sec)["Safety Cameras"][-1] == (
        "Copies of the Previous Files",
        "1 copy on this computer\u00a0· newest: 2026-10-21 12:00")
    click(sec, "Restore…")
    assert _copies(r.asked[-1])[0] == [(COPIES[1], True)]
    _restored(r, sec)
    assert files(r.folder) == BEFORE


def test_a_copy_the_device_already_has_says_there_is_nothing_to_restore(twice):
    r = twice
    sec = maps_page(r)
    click(sec, "Restore…")
    _restored(r, sec)
    click(sec, "Restore…")
    _answered(r, "ok")
    assert told(r) == ("Nothing to Restore", (
        "The safety camera files on the device are as in the copy of 2026-10-21 13:00: nothing "
        "to restore."))
    assert files(r.folder) == BEFORE | written(2, SOUTH)
    assert r.toasts == ["Previous safety camera files restored"]  # of the first time alone


def test_a_restore_that_is_cut_says_to_restore_again_which_goes_on(twice):
    r = twice
    errors = _errors(r)
    r.device.breaks.add("write 006-D9001-00.unl")
    sec = maps_page(r)
    click(sec, "Restore…")
    _answered(r, "ok")
    wait(lambda: errors and sec.loaded and not r.win.busy, "the error")
    assert errors == [("Safety Camera Files Not Restored", (
        "Not every file could be put back (the made-up connection broke). Restore again: it "
        "goes on where it stopped."))]
    click(sec, "Restore…")
    _restored(r, sec)
    assert files(r.folder) == BEFORE | written(2, SOUTH)


def test_no_question_is_asked_of_what_the_page_read_before_a_task_under_way(twice):
    """A button of the group still takes a click in the first moment of another task. Its
    question would be answered once that task has ended, with the regions and the copies the
    page read before it."""
    from openexpress.gui import safety_cameras_group as group

    r = twice
    maps_page(r)
    r.win.busy = True  # as from the start of a task
    try:
        group.ask_restore(r.win)
        group.ask_update(r.win, r.win.safety_cameras.found[0])
    finally:
        r.win.busy = False
    assert r.asked == [] and r.toasts == ["Another operation is in progress"] * 2


def test_the_page_read_again_quietly_asks_garmin_nothing_and_is_not_drawn_anew(twice):
    """Once the folders the device hides are read, the Maps page is read again without a
    spinner and left as it is when nothing changed: the list of safety cameras, which is
    never kept, is not asked for a second time."""
    r = twice
    sec = maps_page(r)
    asked, groups = list(r.server.asked), list(sec.groups)
    sec.read_quietly = True
    try:
        r.win.load_section("maps", force=True)
    finally:
        sec.read_quietly = False
    wait(lambda: not r.win.busy, "the quiet reading")
    assert r.server.asked == asked
    assert len(sec.groups) == len(groups) and all(
        now is before for now, before in zip(sec.groups, groups, strict=True))


def test_a_device_without_a_subscription_is_not_asked_again_by_the_quiet_reading(opened):
    r = opened(CameraServer())
    sec = maps_page(r)
    sec.read_quietly = True
    try:
        r.win.load_section("maps", force=True)
    finally:
        sec.read_quietly = False
    wait(lambda: not r.win.busy, "the quiet reading")
    assert r.server.asked == ["list"]


def test_restore_is_a_task_that_writes_to_the_device(twice):
    r = twice
    tasks = []
    run_task = r.win.run_task
    r.win.run_task = lambda title, fn, *a, **kw: (tasks.append((title, fn)),
                                                 run_task(title, fn, *a, **kw))
    sec = maps_page(r)
    click(sec, "Restore…")
    _restored(r, sec)
    ((title, work),) = [task for task in tasks if task[0] == "Restoring Safety Camera Files…"]
    assert work.writes_to_device and not getattr(work, "lets_the_window_close", False)


def test_restore_in_polish(twice):
    from openexpress import i18n

    r = twice
    i18n.setup("pl")
    sec = maps_page(r)
    assert said(sec)["Fotoradary"][-1] == (
        "Kopie poprzednich plików",
        "2 kopie na tym komputerze\u00a0· najnowsza: 21.10.2026 o\u00a013:00")
    click(sec, "Przywróć…")
    question = r.asked[-1]
    assert question.get_heading() == "Przywrócić pliki fotoradarów?"
    assert question.get_body() == (
        "Pliki regionów zaktualizowanych od wybranej kopii zostaną zapisane tak, jak wtedy "
        "wyglądały. Aktywacje na serwerze Garmina zostają, a\u00a0ponowna aktualizacja "
        "przywróconego regionu wymaga kolejnej aktywacji. Nie wiadomo jeszcze, czy stare pliki "
        "nadal działają po aktywacji.")
    assert [words for words, _chosen in _copies(question)[0]] == [
        "21.10.2026 o\u00a013:00\u00a0· przed aktualizacją 2 regionów",
        "21.10.2026 o\u00a012:00\u00a0· przed aktualizacją 1 regionu"]
    assert question.get_response_label("ok") == "Przywróć"


def test_update_on_a_page_read_before_the_command_line_updated_the_region_activates_nothing(
        opened):
    """The page lists the regions when it is read. A region the command line updates after
    that is looked at again just before its activation: refused, and the page read anew."""
    r = opened(three_regions())
    _put(r.folder, BEFORE)
    errors = _errors(r)
    sec = maps_page(r)
    _update_with_the_engine(r)  # region 2, the smallest, as the command line does it
    click(sec, "Update")
    assert "region 2" in r.asked[-1].get_body()  # as the page still has it
    _answered(r, "ok")
    wait(lambda: errors and sec.loaded and not r.win.busy, "the error")
    assert errors[0][1] == "Region 2 is not updated: up to date."
    assert activations(r.server) == {"activate 2": 1}
    assert files(r.folder) == BEFORE | written(2, SOUTH)
    assert said(sec)["Safety Cameras"][0][1].startswith("1 region to update")


def test_a_folder_that_could_not_be_read_is_said_in_the_group_and_the_maps_stay(opened):
    """The folder of the safety cameras does not list: the group says so and offers nothing;
    the rest of the page, which does not depend on that folder, is read."""
    from fakes import NOT_READ, unread

    r = opened(three_regions())
    _put(r.folder, BEFORE)
    unread(r.device, "POI")
    sec = maps_page(r)
    assert list(said(sec)) == ["On the Device", "Safety Cameras", "Available"]
    assert said(sec)["Safety Cameras"] == [
        ("Safety Camera Subscriptions", "Could not check\n" + NOT_READ.format(folder="POI"))]
    assert buttons(sec, "Safety Cameras") == []
    assert buttons(sec, "Available") == ["Install"]


@pytest.mark.parametrize(("regions", "summary"), [
    ((region(1, NORTH, reinstall=True), region(3, WEST, reinstall=True)), "2 regions left out"),
    ((region(1, NORTH, datatype="Other_Data"),), "1 region not for this device"),
    ((region(1, NORTH, datatype="Other_Data"), region(3, WEST, reinstall=True)),
     "1 region left out\u00a0· 1 region not for this device")])
def test_a_subscription_none_of_whose_regions_is_on_the_device_is_not_up_to_date(
        opened, regions, summary):
    """Up to date is said of regions the device has in Garmin's version, not of those
    openExpress leaves out or the device does not take."""
    r = opened(CameraServer(*regions))
    assert said(maps_page(r))["Safety Cameras"][0] == ("Made-up Cameras", summary)


def test_the_summary_in_polish_counts_the_regions_not_for_this_device(opened):
    r = opened(CameraServer(region(1, NORTH, datatype="Other_Data"),
                            region(2, SOUTH, datatype="Other_Data")), language="pl")
    assert said(maps_page(r))["Fotoradary"][0][1] == "2 regiony nie dla tego urządzenia"
