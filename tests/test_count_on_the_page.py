"""When the space each kind of file takes is counted: only while the page Device Status is open,
never as the device opens or after a write from another page. The real window with a made-up slow
watch: the listing of its folder Music goes on until the test lets it end (`music.set()`), as one
of some hundreds of files does for most of a minute, and the device answers one question at a
time (gvfs over MTP)."""

import json
import shutil
import threading
import types
from datetime import timedelta

import pytest
from fakes import (
    COURSE,
    CameraServer,
    background_ended,
    background_sync,
    descendants,
    iterate,
    program_style,
    wait,
    xml_with,
)
from test_history import CAPACITY, TYPES, UNIT

from openexpress import history, status
from openexpress.device.storage import LocalStorage

pytestmark = pytest.mark.needs_display

SONG = 7_000


class SlowWatch(LocalStorage):
    """`listed`: the folders listed, in order; `music`: set to let the listing of Music end;
    `in_music`: set while it goes on. The free space is `free` and follows the files."""

    def __init__(self, root):
        super().__init__(root)
        self.device_uri = "mtp://made-up-watch/"
        self.usb = types.SimpleNamespace(bus=1, address=7, for_testing=False)
        self.listed: list[str] = []
        self.music, self.in_music = threading.Event(), threading.Event()
        self.free = 4_000_000 + self._files_size()
        self._one_at_a_time = threading.RLock()

    def capacity(self):
        return CAPACITY

    def free_space(self):
        with self._one_at_a_time:
            return self.free - self._files_size()

    def _files_size(self):
        return sum(p.stat().st_size for p in self.root.rglob("*") if p.is_file())

    def _list(self, real_path):
        with self._one_at_a_time:
            self.listed.append(real_path)
            if real_path == "Music":
                self.in_music.set()
                assert self.music.wait(20), "the test left the listing of Music going on"
                self.in_music.clear()
            return super()._list(real_path)


@pytest.fixture
def watch(device_root):
    xml_with(device_root, TYPES)
    (device_root / "Music" / "Zz").mkdir(parents=True)
    (device_root / "Music" / "song.mp3").write_bytes(b"m" * SONG)
    (device_root / "Music" / "Zz" / "other.mp3").write_bytes(b"m")
    st = SlowWatch(device_root)
    yield st
    st.music.set()


@pytest.fixture
def opened(monkeypatch, watch, clock):
    """opened(): the real window with the watch open on its device page, its error logs read."""
    from gi.repository import Gtk

    from openexpress import i18n, service
    from openexpress.connect import GarminClient
    from openexpress.gui import detection
    from openexpress.gui.app import MainWindow
    from openexpress.gui.device_page import diagnostics_state
    from openexpress.settings import Settings

    for name in ("_start", "_want_account", "_show_device_picture", "_check_updates_quietly",
                 "_check_maps_quietly", "_load_app_icons", "_fetch_account", "_on_mount_added",
                 "_on_mount_removed", "_remember_geometry"):
        monkeypatch.setattr(MainWindow, name, lambda self, *a, **kw: None)
    monkeypatch.setattr(MainWindow, "_poll_usb", lambda self, clock=None: True)
    monkeypatch.setattr(MainWindow, "_background_enabled", lambda self: False)
    before = set(threading.enumerate())
    windows = []
    settings = Gtk.Settings.get_default()
    settings.set_property("gtk-enable-animations", False)

    def make():
        s = service.DeviceSession(watch, service.read_device(watch, found_now=True), Settings(),
                                  GarminClient(Settings(), session=CameraServer()))
        monkeypatch.setattr(detection, "detect_devices", lambda current_uri=None: s)
        i18n.setup("en")
        program_style()
        win = MainWindow(None)
        windows.append(win)
        win.set_default_size(1000, 900)
        win.present()
        win.refresh_device()
        wait(lambda: win.session is s and not win.busy and diagnostics_state(s) == "read",
             "the watch opened, its error logs read")
        return win

    try:
        yield make
    finally:
        watch.music.set()
        try:
            background_ended(before)
        finally:
            for win in windows:
                win.destroy()
            settings.reset_property("gtk-enable-animations")


def counted_before(clock, days=1, **fields) -> None:
    """The device log with a connection `days` ago that counted its storage."""
    at = clock.current - timedelta(days=days)
    where = history.path(UNIT)
    where.parent.mkdir(parents=True, exist_ok=True)
    where.write_text(json.dumps({
        "v": 1, "time": at.astimezone().isoformat(timespec="seconds"), "conn": "made-up-earlier",
        "via": "mtp", "software": "21.18", "categories": {"music": 5_000_000, "logs": 0},
        "capacity": CAPACITY, "free": 3_000_000, "errors": 0, "error_logs": 1, "crashes": [],
        **fields}) + "\n")


def open_status(win) -> None:
    win.select_section("status")
    wait(lambda: win.sections["status"].loaded and not win.busy, "the page Device Status")


def details(root):
    """The row Category Details below `root`; None: not there."""
    return next((w for w in descendants(root) if hasattr(w, "get_title")
                 and hasattr(w, "get_subtitle") and w.get_title() == "Category Details"), None)


def said(win) -> str | None:
    row = details(win.sections["status"].stack)
    return row.get_subtitle().replace("\u00a0", " ") if row is not None else None


def last_line() -> dict:
    return history.read(UNIT).lines[-1]


def test_opening_the_device_never_counts_its_storage(opened, watch):
    """The device is free as soon as its error logs are read: its line is in the device log, with
    its free space, and nothing listed Music."""
    opened()
    iterate(0.3)
    assert "Music" not in watch.listed
    assert last_line()["categories"] == {} and last_line()["free"] == 4_000_000


def test_the_first_time_the_page_is_there_while_the_storage_is_counted(opened, watch):
    win = opened()
    open_status(win)
    wait(watch.in_music.is_set, "the count at Music")
    assert win.sections["status"].stack.get_visible_child_name() == "content"
    assert said(win) == "Counting…"
    watch.music.set()
    wait(lambda: said(win) == "Counted just now", "the storage counted")
    assert last_line()["categories"]["music"] == SONG + 1
    assert win.status_facts.categories["music"] == SONG + 1


def test_the_page_shows_the_last_count_with_its_date_until_the_new_one(opened, watch, clock):
    counted_before(clock)
    win = opened()
    open_status(win)
    wait(watch.in_music.is_set, "the count at Music")
    assert said(win) == "Counted yesterday, 12:00 · Counting…"
    assert win.status_facts.categories["music"] == 5_000_000
    assert win.status_facts.free == 4_000_000  # of now, never the one of that count
    watch.music.set()
    wait(lambda: said(win) == "Counted just now", "the storage counted")


def test_a_fresh_count_is_kept_with_its_date_for_the_next_start_of_the_program(opened, watch,
                                                                               clock):
    counted_before(clock)
    watch.music.set()
    first = opened()
    clock.current += timedelta(hours=1)  # the count has a date of its own, not the connection's
    open_status(first)
    wait(lambda: said(first) == "Counted just now", "the storage counted")
    first.destroy()
    clock.current += timedelta(days=1)
    watch.usb.address += 1  # plugged in anew
    watch.free -= 4096  # its own logs of the day
    watch.music.clear()
    win = opened()
    open_status(win)
    wait(watch.in_music.is_set, "the count at Music")
    assert said(win) == "Counted yesterday, 13:00 · Counting…"
    assert win.status_facts.categories["music"] == SONG + 1  # not the 5 MB counted before it


def write(win, watch, work=lambda: None) -> None:
    """A task of another page that writes to the device: a megabyte less is free after it."""
    from openexpress.gui.tasks import writes_to_device

    def task():
        work()
        watch.free -= 1_000_000

    win.run_task("Copying…", writes_to_device(task), lambda _r: None)


def test_a_write_from_another_page_counts_nothing_and_makes_the_count_an_older_one(
        opened, watch, clock):
    """The free space and the memory dumps are read at once, for the device log too (its page
    once the device is gone); the kinds of file keep their date, said to be from before."""
    counted_before(clock)
    win = opened()
    clock.current += timedelta(minutes=1)
    write(win, watch)
    wait(lambda: not win.busy and last_line()["free"] == 3_000_000, "the free space of now")
    iterate(0.2)
    assert "Music" not in watch.listed
    assert win.session.space == (3_000_000, CAPACITY)
    kept = status.read_kept(UNIT)
    assert (kept.free, kept.categories["music"]) == (3_000_000, 5_000_000)
    open_status(win)
    wait(watch.in_music.is_set, "the count at Music")
    assert said(win) == "Counted yesterday, 12:00, before the latest changes · Counting…"
    clock.current += timedelta(minutes=1)
    watch.music.set()
    wait(lambda: "before" not in said(win) and "Counting" not in said(win), "counted")


@pytest.mark.parametrize("page", ["not opened yet", "opened before"])
def test_the_page_after_a_background_sync_that_wrote_says_its_count_is_from_before(
        opened, watch, clock, monkeypatch, page):
    """The background service is another process: the window learns of it from the device log."""
    counted_before(clock)
    win = opened()
    when = "yesterday, 12:00"
    if page == "opened before":
        watch.music.set()
        open_status(win)
        wait(lambda: said(win) == "Counted just now", "the first count")
        win.select_section("watch")
        watch.music.clear()
        when = "1 min ago"
    clock.current += timedelta(minutes=1)
    with monkeypatch.context() as patched:
        assert background_sync(SlowWatch(watch.root), [COURSE], patched) == [COURSE["messageid"]]
    open_status(win)
    wait(watch.in_music.is_set, "the count at Music")
    wait(lambda: said(win) == f"Counted {when}, before the latest changes · Counting…",
         "the count said to be from before")
    watch.music.set()
    wait(lambda: said(win) == "Counted just now", "counted")


def test_a_count_during_which_a_background_sync_wrote_is_from_before_it(opened, watch, clock,
                                                                        monkeypatch):
    win = opened()
    open_status(win)
    wait(watch.in_music.is_set, "the count at Music")
    clock.current += timedelta(minutes=1)
    with monkeypatch.context() as patched:
        background_sync(SlowWatch(watch.root), [COURSE], patched)
    watch.music.set()
    wait(lambda: said(win) == "Counted 1 min ago, before the latest changes", "counted")


def test_a_write_while_the_page_is_open_is_counted_once_it_ends(opened, watch, clock):
    watch.music.set()
    win = opened()
    open_status(win)
    wait(lambda: said(win) == "Counted just now", "the first count")
    (watch.root / "Music" / "song.mp3").unlink()
    clock.current += timedelta(minutes=1)
    write(win, watch)
    wait(lambda: not win.busy and win.status_facts.categories.get("music") == 1,
         "counted after the write")
    assert said(win) == "Counted just now"
    assert last_line()["categories"]["music"] == 1 and last_line()["free"] == 3_000_000 + SONG


def test_a_write_waits_for_the_folder_being_listed_never_for_the_whole_count(opened, watch):
    """The count stops between two folders: one abandoned within a folder would stay in gvfs and
    keep the device from being unmounted. It begins again after the write."""
    win = opened()
    open_status(win)
    wait(watch.in_music.is_set, "the count at Music")
    wrote = []
    before = len(watch.listed)
    write(win, watch, lambda: wrote.append(watch.listed[before:]))
    iterate(0.3)
    assert wrote == []  # the folder is still being listed
    watch.music.set()
    wait(lambda: wrote, "the write")
    assert wrote == [[]]  # no folder after Music was listed before it
    wait(lambda: not win.busy and said(win) == "Counted just now", "counted after it")


@pytest.mark.parametrize("from_a_button", [False, True], ids=["a task", "a button's task"])
def test_a_write_that_waits_for_the_count_says_so_at_once_and_the_window_stays_free(
        opened, watch, from_a_button):
    from gi.repository import Gtk

    from openexpress.gui.tasks import writes_to_device

    win = opened()
    open_status(win)
    wait(watch.in_music.is_set, "the count at Music")
    writing, go_on = threading.Event(), threading.Event()

    def task():
        writing.set()
        assert go_on.wait(20)

    win.run_task("Copying…", writes_to_device(task), lambda _r: None,
                 button=Gtk.Button(label="Copy") if from_a_button else None)
    # In the same turn of the loop as the click.
    assert win.busy and win.action_bar.get_reveal_child() and win.unplug_label.get_visible()
    assert win.progress_label.get_text().replace("\u00a0", " ") == (
        "Copying… · Counting Storage by Category…")
    win.select_section("watch")
    iterate(0.2)
    assert win.pages.get_visible_child_name() == "watch"
    assert win.busy_spinner.get_visible() and not writing.is_set()
    assert "Counting" in win.progress_label.get_text()
    watch.music.set()
    wait(writing.is_set, "the write")
    wait(lambda: win.progress_label.get_text() == "Copying…", "only the write's own words")
    go_on.set()
    wait(lambda: not win.busy, "the write done")


def test_leaving_the_page_stops_the_count_and_coming_back_begins_it_again(opened, watch, clock):
    counted_before(clock)
    win = opened()
    open_status(win)
    wait(watch.in_music.is_set, "the count at Music")
    win.select_section("watch")  # at once: nothing waits for the device
    assert win.pages.get_visible_child_name() == "watch" and not win.busy
    watch.music.set()
    iterate(0.3)
    assert "Music/Zz" not in watch.listed
    assert last_line()["categories"] == {}  # half a count is never kept
    win.select_section("status")
    wait(lambda: said(win) == "Counted just now", "counted once it is open again")


@pytest.mark.parametrize("stopped_by", ["another page", "a task"])
def test_a_count_stopped_half_way_leaves_the_last_one_with_its_date(opened, watch, clock,
                                                                    stopped_by):
    watch.music.set()
    win = opened()
    open_status(win)
    wait(lambda: said(win) == "Counted just now", "the first count")
    before = last_line()
    (watch.root / "Music" / "song.mp3").unlink()
    win.select_section("watch")
    watch.music.clear()
    clock.current += timedelta(minutes=5)
    win.select_section("status")
    wait(watch.in_music.is_set, "the second count at Music")
    if stopped_by == "another page":
        win.select_section("watch")
    else:
        go_on = threading.Event()
        win.run_task("Reading…", lambda: go_on.wait(20))
    watch.music.set()
    wait(win.session.counting.is_set, "the count stopped")
    assert last_line() == before
    assert said(win) == "Counted 5 min ago"
    assert win.status_facts.categories == before["categories"]
    if stopped_by == "a task":
        go_on.set()
        wait(lambda: said(win) == "Counted just now", "counted after the task")


def test_the_storage_of_one_device_is_never_shown_for_another(opened, watch, clock, tmp_path,
                                                              monkeypatch):
    """The first one was counted yesterday, and is being counted again when it is unplugged and
    another one is opened: neither the log of the first nor that count is told of the other."""
    from openexpress import service
    from openexpress.gui import detection
    from openexpress.gui.connected import close_as_unplugged

    counted_before(clock)
    win = opened()
    open_status(win)
    wait(watch.in_music.is_set, "the count of the first at Music")
    first = win.session
    shutil.copytree(watch.root, tmp_path / "other")
    (tmp_path / "other" / "Music" / "song.mp3").write_bytes(b"m" * 41)
    xml = tmp_path / "other" / "GARMIN" / "GarminDevice.xml"
    xml.write_text(xml.read_text().replace(str(UNIT), str(UNIT + 1)))
    other = SlowWatch(tmp_path / "other")
    other.device_uri, other.usb.address = "mtp://made-up-other/", 8
    second = service.DeviceSession(other, service.read_device(other, found_now=True),
                                   first.settings, first.client)
    try:
        close_as_unplugged(win)
        monkeypatch.setattr(detection, "detect_devices", lambda current_uri=None: second)
        win.refresh_device()
        wait(lambda: win.session is second and not win.busy, "the other one opened")
        open_status(win)
        wait(other.in_music.is_set, "the count of the other at Music")
        assert said(win) == "Counting…" and win.status_facts.categories == {}
        watch.music.set()
        wait(first.counting.is_set, "the count of the first ended")
        assert said(win) == "Counting…" and win.status_facts.categories == {}
        other.music.set()
        wait(lambda: said(win) == "Counted just now", "the other one counted")
        assert win.status_facts.categories["music"] == 41 + 1
        assert history.read(UNIT + 1).lines[-1]["categories"]["music"] == 41 + 1
    finally:
        other.music.set()


def test_the_page_opened_again_is_counted_again(opened, watch, clock):
    watch.music.set()
    win = opened()
    open_status(win)
    wait(lambda: said(win) == "Counted just now", "the first count")
    (watch.root / "Music" / "song.mp3").unlink()
    win.select_section("watch")
    clock.current += timedelta(minutes=5)
    win.select_section("status")
    wait(lambda: win.status_facts.categories["music"] == 1, "counted again")


def test_a_count_that_fails_is_not_tried_again_and_again(opened, watch, monkeypatch):
    from openexpress.device.storage import DeviceError

    watch.music.set()
    win = opened()
    tries = []

    def fails(*_args, **_kwargs):
        tries.append(1)
        raise DeviceError("made-up failure")

    monkeypatch.setattr(history, "count", fails)
    open_status(win)
    iterate(0.5)
    assert tries == [1]
    assert said(win) == "Not counted yet"


def test_a_removal_is_not_held_up_by_the_count(opened, watch, monkeypatch):
    """The work of a removal reads the free space and the dumps; the kinds of file are counted
    on the page after it."""
    from openexpress import freeing
    from openexpress.gui import status_page

    win = opened()
    freed, _change = status_page._then_counted(win.session, lambda freed: freeing.Freed(
        removed=[("GARMIN/Debug/dump/a.zip", 1)]))()
    assert freed.removed and "Music" not in watch.listed


# --- a device not connected --------------------------------------------------------------------


def kept_page(win, watch):
    """The page Device Status of the watch once it is unplugged."""
    from openexpress import known_devices

    win.session = None
    win.show_no_device()
    iterate(0.1)
    win._show_remembered(known_devices.load()[UNIT], types.SimpleNamespace(
        image_part_number="", image_url=None, category="watch", description="Test watch",
        image_source=None))
    wait(lambda: win.kept_status is not None, "its records read")
    win.remembered.status_row.emit("activated")
    iterate(0.1)
    return win.kept_status.page


def test_a_device_never_counted_says_so_once_it_is_unplugged(opened, watch):
    row = details(kept_page(opened(), watch))
    assert row is not None and row.get_subtitle() == (
        "Not counted yet; connect the device and open Device Status")


def test_the_records_tell_the_last_count_and_the_last_connection_by_their_own_dates(
        opened, watch, clock):
    counted_before(clock, days=3)
    win = opened()
    page = kept_page(win, watch)
    facts = win.kept_status.facts
    assert details(page).get_subtitle() == "Counted 3 days ago"
    assert facts.categories["music"] == 5_000_000 and facts.free == 4_000_000
    assert win.remembered.status_row.get_subtitle().endswith(
        clock.current.strftime("as of %Y-%m-%d %H:%M"))
