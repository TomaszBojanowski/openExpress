"""The cable out while a map is copied to the device over MTP: what the device is left with, what
is said of the map once it is plugged in again, and that it can be installed then with nothing
downloaded again. The device is a folder (file://); the copy of gvfs is made up, as is what the
device keeps of the file that was being written. All maps, sizes and part numbers are made up."""

import base64
import errno
import json
from pathlib import Path

import pytest
import requests
from fakes import (
    MapServer,
    img_header,
    listed_files,
    map_pauses,
    maps_window,
    offered_map,
    xml_with,
)

from openexpress import cli, history, maps, ownmaps
from openexpress.connect import lower_keys
from openexpress.device import gio_storage
from openexpress.device.gio_storage import GarminUsb, GioStorage
from openexpress.device.storage import CopyNotStarted, DeviceDisconnected, DeviceError
from openexpress.device.xmldevice import parse

NEW = [("Garmin/D9001020A.img", "006-D9001-20", b"n" * 100_000),
       ("Garmin/D9001020B.typ", "006-D9003-20", b"n" * 1000)]
TOTAL = sum(len(data) for _path, _part, data in NEW)
# What the device has before: another version under other names, one under the same names, nothing.
BEFORE = {
    "other-names": [("Garmin/D9001019A.img", "006-D9001-19", b"o" * 90_000),
                    ("Garmin/D9001019B.typ", "006-D9003-19", b"o" * 900)],
    "same-names": [(path, part.replace("-20", "-19"), b"o" * (len(data) - 77))
                   for path, part, data in NEW],
    "none": [],
}
OTHER = [("Garmin/D9002020A.img", "006-D9002-20", b"p" * 5000)]
MAPS_TYPE = """<DataType><Name>NMaps</Name>
   <File><Location><Path>Garmin</Path><FileExtension>img</FileExtension></Location>
    <TransferDirection>InputToUnit</TransferDirection></File></DataType>
  <UpdateFile>"""
INCOMPLETE = ("The map on the device is incomplete. Connect the device and install the map again. "
              "You won't have to download it again.")
PLACES = {"start": 0.001, "half": 0.5, "end": 0.999, "unlock": None}


class Cable:
    """A device over MTP whose cable goes out as the copy reaches `at` (a part of the bytes of
    the copy; None: its unlock file). `leaves`: what is then under the name of the file being
    written: "nothing", the bytes "cut" there, or a file of the "declared" size, not all of it
    written. `gone` False: the copy fails there while the device stays."""

    def __init__(self, root):
        self.root, self.armed, self.done = root, False, 0
        self.forgets = False  # the downloaded file is gone from the computer too

    def goes_out(self, at, leaves, total=TOTAL, gone=True):
        self.at, self.leaves, self.total, self.gone = at, leaves, total, gone
        self.done, self.armed = 0, True

    def plugged_in(self):
        self.armed = False
        away = self.root.with_name("unplugged")
        if away.exists():
            away.rename(self.root)

    def storage(self):
        storage = GioStorage(self.root.as_uri())
        storage.usb = GarminUsb(None, bus=1, address=5)
        return storage

    def copy(self, storage, local, real_path, progress, what):
        data, target = Path(local).read_bytes(), self.root / real_path
        target.unlink(missing_ok=True)  # as gvfs: the file under the name goes first
        if (attempt := storage._attempts.get(real_path)) is not None:
            attempt.progressed = True
        unlock = real_path.casefold().endswith(".gma")
        if self.armed and (unlock if self.at is None else not unlock and (
                self.done + len(data) > self.at * self.total)):
            part = 1 if unlock else min(max(1, int(self.at * self.total) - self.done),
                                        len(data) - 1)
            if self.leaves != "nothing":
                target.write_bytes(data[:part] + (bytes(len(data) - part)
                                                  if self.leaves == "declared" else b""))
            if self.forgets:
                Path(local).unlink()
            if self.gone:
                self.root.rename(self.root.with_name("unplugged"))
            raise DeviceError(f"{what}: the words of gvfs")
        target.write_bytes(data)
        self.done += len(data)


@pytest.fixture
def cable(device_root, xdg, monkeypatch):
    cable = Cable(device_root)
    map_pauses(monkeypatch)
    monkeypatch.setattr(GioStorage, "_copy_local",
                        lambda storage, *args: cable.copy(storage, *args))
    monkeypatch.setattr(gio_storage, "usb_still_there", lambda usb: device_root.exists())
    return cable


def the_device(root, unit_id=None):
    device = parse((root / "GARMIN/GarminDevice.xml").read_bytes())
    if unit_id is not None:
        device.unit_id = unit_id
    return device


def unlock(_identifier):
    return {"unlocks": [{"filename": "Garmin/UNLOCK.gma",
                         "gma": base64.b64encode(b"UNLOCK").decode()}]}


def offered(state, old, others=()):
    answer = [offered_map("North", NEW, state=state, remove=[(p, n) for p, n, _d in old]), *others]
    return maps.read_maps(lower_keys({"maps": answer}))[0]


def looked(cable, state, old, others=(), device=None):
    """The maps of Garmin's answer as they are matched with the device now."""
    found = offered(state, old, others)
    device = device or the_device(cable.root)
    history.note_connection(device, cable.storage(), count_kinds=False)
    maps.mark_waiting(cable.storage(), found, device)
    return found


def install(cable, found, m=None):
    """What was downloaded for it."""
    server = MapServer([]).holds(*NEW, *OTHER)
    maps.install(m or found[0], found, cable.storage(), unlock, session=server,
                 device=the_device(cable.root))
    return [asked for asked in server.asked if asked.startswith("get")]


def with_old(cable, old):
    for path, _part, data in old:
        (cable.root / path.replace("Garmin", "GARMIN")).write_bytes(data)
    xml = cable.root / "GARMIN/GarminDevice.xml"
    before = xml.read_text()
    xml_with(cable.root, listed_files(*old))
    return before


def interrupted(cable, old, at=0.5, leaves="cut", gone=True, others=()):
    """The install of North stopped by the cable, which is then plugged in again: the device has
    written its list anew, without the map it does not have whole."""
    before = with_old(cable, old)
    found = looked(cable, 1 if old else 0, old, others)
    cable.goes_out(at, leaves, gone=gone)
    with pytest.raises(DeviceError) as error:
        install(cable, found)
    cable.plugged_in()
    (cable.root / "GARMIN/GarminDevice.xml").write_text(before)
    return error.value


@pytest.mark.parametrize("leaves", ["nothing", "cut", "declared"])
@pytest.mark.parametrize("at", PLACES)
@pytest.mark.parametrize("before", BEFORE)
def test_a_map_whose_copy_stopped_is_incomplete_and_is_installed_again(cable, before, at, leaves):
    old = BEFORE[before]
    error = interrupted(cable, old, PLACES[at], leaves)
    assert isinstance(error, DeviceDisconnected) and str(error) == INCOMPLETE
    found = looked(cable, 0, old)
    m = found[0]
    assert (m.incomplete, m.status, m.waiting) == (True, "incomplete on the device", None)
    assert maps.can_install(m) and not m.passed_over
    assert install(cable, found) == []  # nothing downloaded again
    for path, _part, data in NEW:
        assert (cable.root / path.replace("Garmin", "GARMIN")).read_bytes() == data
    assert (cable.root / "GARMIN/UNLOCK.gma").read_bytes() == b"UNLOCK"
    assert looked(cable, 0, old)[0].waiting == maps.WAIT_INSTALL


@pytest.mark.parametrize("state", [1, 2])
def test_it_stays_incomplete_whatever_the_server_says(cable, state):
    """A device may list a file it has only a part of."""
    interrupted(cable, [], leaves="declared")
    found = offered(state, [])
    found[0].is_reinstall = True
    maps.mark_waiting(cable.storage(), found, the_device(cable.root))
    assert found[0].incomplete and not found[0].update_available


def test_a_newer_version_on_the_device_is_never_offered_the_older_one(cable):
    interrupted(cable, [])
    m = looked(cable, 3, [])[0]
    assert m.newer_on_device and not m.incomplete


def test_only_that_map_of_that_device_is_incomplete(cable):
    others = [offered_map("South", OTHER)]
    interrupted(cable, [], leaves="nothing", others=others)
    assert [m.incomplete for m in looked(cable, 0, [], others)] == [True, False]
    another = the_device(cable.root, unit_id=1234)
    assert not looked(cable, 0, [], others, device=another)[0].incomplete
    # The other map copied whole says nothing of this one.
    found = looked(cable, 0, [], others)
    install(cable, found, found[1])
    assert looked(cable, 0, [], others)[0].incomplete


def test_it_is_known_at_a_later_connection_and_in_a_newer_version(cable):
    interrupted(cable, [])
    device = the_device(cable.root)
    where = history.path(device.unit_id)
    line = json.loads(where.read_text().splitlines()[-1])
    line.pop("unfinished")
    with where.open("a") as f:  # the next connection
        f.write(json.dumps({**line, "conn": "another"}) + "\n")
    newer = [(path, part.replace("-20", "-21"), data) for path, part, data in NEW]
    found = maps.read_maps(lower_keys({"maps": [offered_map("North", newer)]}))[0]
    maps.mark_waiting(cable.storage(), found, device)
    assert found[0].incomplete


@pytest.mark.parametrize("state", [0, 1, 2])
@pytest.mark.parametrize("leaves", ["nothing", "cut", "declared"])
def test_the_user_can_remove_what_is_there_of_it(cable, leaves, state):
    """Also the files the install wrote, which the server does not name among those to remove."""
    interrupted(cable, [], PLACES["end"], leaves)
    found = looked(cable, state, [])
    assert found[0].incomplete and found[0].removable
    maps.uninstall(found[0], found, cable.storage(), device=the_device(cable.root))
    assert [p.name for p in (cable.root / "GARMIN").iterdir() if p.name.startswith("D9001")] == []
    m = looked(cable, 0, [])[0]
    assert not m.incomplete and not m.passed_over and m.waiting is None


def test_what_is_removed_of_it_is_never_a_file_of_another_map(cable):
    shared = (NEW[1][0], NEW[1][1], NEW[1][2])
    others = [offered_map("South", [*OTHER, shared], state=1)]
    interrupted(cable, [], PLACES["unlock"], others=others)
    found = looked(cable, 0, [], others)
    maps.uninstall(found[0], found, cable.storage(), device=the_device(cable.root))
    assert [p.name for p in (cable.root / "GARMIN").iterdir() if p.name.startswith("D9001")] == [
        "D9001020B.typ"]


def test_a_newer_version_by_another_program_ends_it_for_good(cable):
    """The device lists the image in a later version than the one whose copy stopped: whatever
    the server answers then, also once its catalog has that version."""
    interrupted(cable, [])
    newer = [(path, part.replace("-20", "-21"), data) for path, part, data in NEW]
    before = with_old(cable, newer)
    assert not looked(cable, 0, [])[0].incomplete  # the server's older catalog
    found = maps.read_maps(lower_keys({"maps": [offered_map("North", newer, state=1)]}))[0]
    found[0].is_reinstall = True
    maps.mark_waiting(cable.storage(), found, the_device(cable.root))
    assert not found[0].incomplete and found[0].in_place
    (cable.root / "GARMIN/GarminDevice.xml").write_text(before)  # removed there since
    assert not looked(cable, 0, [])[0].incomplete


def test_the_same_version_listed_by_the_device_does_not_end_it(cable):
    """A device lists a file by its start: that does not tell a whole one from a part. Installed
    again, it is whole."""
    interrupted(cable, [], leaves="declared")
    with_old(cable, NEW)
    found = looked(cable, 1, [])
    assert found[0].incomplete
    install(cable, found)
    found = offered(1, [])
    found[0].is_reinstall = True
    maps.mark_waiting(cable.storage(), found, the_device(cable.root))
    assert not found[0].incomplete and found[0].in_place


def test_a_copy_that_failed_with_the_device_still_there_is_incomplete_too(cable):
    error = interrupted(cable, [], gone=False)
    assert not isinstance(error, DeviceDisconnected) and "the words of gvfs" in str(error)
    assert looked(cable, 0, [])[0].incomplete


# --- an install stopped before anything on the device changed ----------------------------------


def _busy(*_args):
    raise CopyNotStarted("the device is busy")


def _no_activation(cable, m, mp):
    def refused(_identifier):
        raise requests.ConnectionError("no answer")

    maps.install(*m, cable.storage(), refused, session=MapServer([]).holds(*NEW),
                 sleep=lambda s: None, device=the_device(cable.root))


def _no_internet(cable, m, mp):
    class Offline:
        def get(self, *args, **kwargs):
            raise requests.ConnectionError("no answer")

    maps.install(*m, cable.storage(), unlock, session=Offline(), device=the_device(cable.root))


def _device_full(cable, m, mp):
    mp.setattr(GioStorage, "free_space", lambda storage: 1000)
    install(cable, m[1])


def _computer_full(cable, m, mp):
    def full(*args):
        raise OSError(errno.ENOSPC, "No space left on device")

    mp.setattr(gio_storage.shutil, "copyfile", full)
    mp.setattr(gio_storage, "in_flatpak", lambda: True)
    install(cable, m[1])


def _write_refused(cable, m, mp):
    mp.setattr(GioStorage, "_delete", _busy)
    mp.setattr(GioStorage, "_copy_local", _busy)
    install(cable, m[1])


def _listing_after_the_cable(cable, m, mp):
    """The cable goes out after the download, before the first change."""
    def gone(*_args, **_kwargs):
        raise DeviceDisconnected

    mp.setattr(maps, "_log_old_kept", lambda *a: mp.setattr(GioStorage, "resolve", gone))
    mp.setattr(GioStorage, "_target", gone)
    install(cable, m[1])


def _cancelled_at(words):
    def cancelled(cable, m, mp):
        def progress(step):
            if words in str(step):
                raise KeyboardInterrupt

        maps.install(*m, cable.storage(), unlock, session=MapServer([]).holds(*NEW),
                     progress=progress, device=the_device(cable.root))

    return cancelled


STOPS = {"no activation": _no_activation, "no internet": _no_internet,
         "device full": _device_full, "computer full": _computer_full,
         "device busy": _write_refused, "cable out before it": _listing_after_the_cable,
         "cancelled while downloading": _cancelled_at("Downloading"),
         "cancelled before the first file": _cancelled_at("Removing old map files")}


# What is changed first: an old file removed ("other-names"), or a new one written over it.
@pytest.mark.parametrize("before, stop", [
    (before, stop) for before in ("other-names", "same-names") for stop in STOPS
    if (before, stop) not in (("other-names", "computer full"),
                              ("same-names", "cancelled before the first file"))])
def test_a_map_nothing_of_which_changed_stays_as_it_was(cable, monkeypatch, before, stop):
    """And one that was incomplete before stays incomplete."""
    old = BEFORE[before]

    def files():
        return {p.name: p.read_bytes() for p in (cable.root / "GARMIN").glob("*.*")}

    def stopped(found):
        held = files()
        with monkeypatch.context() as mp, pytest.raises((Exception, KeyboardInterrupt)) as error:
            STOPS[stop](cable, (found[0], found), mp)
        assert files() == held
        return error.value

    with_old(cable, old)
    found = looked(cable, 1, old)
    assert found[0].update_available and not found[0].incomplete
    assert str(stopped(found)) != INCOMPLETE
    m = looked(cable, 1, old)[0]
    assert m.update_available and not m.incomplete and m.waiting is None

    history.note_map_copy(the_device(cable.root), cable.storage(), *maps._copied(m))
    stopped(looked(cable, 1, old))
    assert looked(cable, 1, old)[0].incomplete


def test_the_note_is_there_as_the_first_change_begins(cable, monkeypatch):
    """The program may end in the middle of it, with nothing said."""
    old = BEFORE["other-names"]
    with_old(cable, old)
    found = looked(cable, 1, old)
    seen = []
    delete = GioStorage._delete

    def deleted(storage, path):
        seen.append(history.unfinished_maps(the_device(cable.root), storage))
        delete(storage, path)

    monkeypatch.setattr(GioStorage, "_delete", deleted)
    install(cable, found)
    assert seen[0] == {"006-D9001": 20}


@pytest.mark.parametrize("removed", [True, False])
def test_the_cable_out_at_the_removal_of_an_old_file(cable, monkeypatch, removed):
    """Whether it is still there is not known then: incomplete."""
    old = BEFORE["other-names"]
    with_old(cable, old)
    found = looked(cable, 1, old)

    def cut(storage, path):
        if removed:
            (cable.root / path).unlink()
        raise DeviceDisconnected

    with monkeypatch.context() as mp:
        mp.setattr(GioStorage, "_delete", cut)
        with pytest.raises(DeviceDisconnected) as error:
            install(cable, found)
    assert str(error.value) == INCOMPLETE and looked(cable, 1, old)[0].incomplete


def test_no_promise_of_a_download_that_is_not_there(cable):
    with_old(cable, [])
    found = looked(cable, 0, [])
    cable.goes_out(0.5, "cut")
    cable.forgets = True
    with pytest.raises(DeviceDisconnected) as error:
        install(cable, found)
    assert str(error.value) == str(DeviceDisconnected())


# --- a map of the user's own ------------------------------------------------------------------


@pytest.fixture
def own_map(cable, tmp_path):
    """A device with a folder for maps, and a map of the user's on the computer."""
    xml = cable.root / "GARMIN/GarminDevice.xml"
    xml.write_text(xml.read_text().replace("<UpdateFile>", MAPS_TYPE, 1))
    local = tmp_path / "my.img"
    local.write_bytes(img_header(b"Sometown") + b"\7" * 50_000)
    return local


def add_own(cable, local):
    device = the_device(cable.root)
    ownmaps.add(ownmaps.plan_add(device, cable.storage(), [], local), device, cable.storage())


@pytest.mark.parametrize("leaves", ["nothing", "cut", "declared"])
@pytest.mark.parametrize("at", ["start", "half", "end"])
def test_what_is_left_of_an_own_map_can_be_removed_and_the_map_added_again(
        cable, own_map, at, leaves):
    cable.goes_out(PLACES[at], leaves, total=own_map.stat().st_size)
    with pytest.raises(DeviceDisconnected) as error:
        add_own(cable, own_map)
    assert str(error.value) == str(DeviceDisconnected())
    cable.plugged_in()
    device = the_device(cable.root)
    seen = ownmaps.overview(device, cable.storage(), [])
    left = [] if leaves == "nothing" else ["my.img"]
    assert [m.filename for m in seen.maps] == left
    assert (seen.removable, seen.unfinished, seen.foreign) == (set(left), set(left), set())
    for name in left:
        ownmaps.remove(ownmaps.plan_remove(device, cable.storage(), [], name), device,
                       cable.storage())
    add_own(cable, own_map)
    assert (cable.root / "GARMIN/my.img").read_bytes() == own_map.read_bytes()
    seen = ownmaps.overview(device, cable.storage(), [])
    assert (seen.removable, seen.unfinished) == ({"my.img"}, set())


def test_an_own_map_whose_rest_was_removed_at_once_is_not_on_the_list(cable, own_map):
    cable.goes_out(0.5, "cut", total=own_map.stat().st_size, gone=False)
    with pytest.raises(maps.MapError, match="The incomplete file was removed"):
        add_own(cable, own_map)
    assert ownmaps.recorded(the_device(cable.root)) == []


# --- as it is shown -----------------------------------------------------------------------------


def test_the_maps_command_lists_it_as_incomplete(cable, monkeypatch, capsys):
    interrupted(cable, [])
    found = looked(cable, 0, [], [offered_map("South", OTHER)])
    monkeypatch.setattr(cli, "_load_maps", lambda args, client, own=False: (
        cable.storage(), the_device(cable.root), found, len(found)))
    assert cli.main(["maps"]) == 0
    out = capsys.readouterr().out
    assert [line.split() for line in out.splitlines() if "North" in line] == [
        ["North", "incomplete", "on", "the", "device"]]
    assert "1 more map is available" in out


@pytest.mark.needs_display
def test_the_maps_page_shows_it_on_the_device_with_install(cable, own_map):
    from gi.repository import Adw, Gtk

    from openexpress.gui.app import MainWindow
    from openexpress.gui.window_tasks import descendants

    cable.goes_out(0.5, "cut", total=own_map.stat().st_size)
    with pytest.raises(DeviceDisconnected):
        add_own(cable, own_map)
    cable.plugged_in()
    with_maps = (cable.root / "GARMIN/GarminDevice.xml").read_text()
    interrupted(cable, [])
    assert (cable.root / "GARMIN/GarminDevice.xml").read_text() == with_maps
    found = looked(cable, 0, [], [offered_map("South", OTHER)])
    win, _reloads = maps_window(cable.storage())
    win.show_own_maps = lambda own: MainWindow.show_own_maps(win, own)
    win._own_map_subtitle = MainWindow._own_map_subtitle
    win._add_map_text, win.choose_map = MainWindow._add_map_text, None
    MainWindow.show_maps(win, (found, len(found)), ownmaps.overview(
        the_device(cable.root), cable.storage(), found))
    shown = [(row.get_title(), row.get_subtitle(),
              [b.get_label() or "" for b in descendants(row) if isinstance(b, Gtk.Button)])
             for group in win.sections["maps"].groups for row in group.rows
             if isinstance(row, Adw.ActionRow)]
    assert ("North", "TopoActive\u00a0· incomplete on the device", ["Install", ""]) in shown
    assert [s for s in shown if s[0] == "Sometown"] == [
        ("Sometown", "my.img\u00a0· 25.3\u00a0kB\u00a0· incomplete on the device", [""])]
