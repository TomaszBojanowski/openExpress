"""A Garmin drive that the system has not mounted (on KDE only a file manager mounts it), seen
through Gio.VolumeMonitor's volumes: its tile, mounted when chosen; what is not listed (no
medium, ejected by openExpress, no gvfs); the USB states of a drive removed safely or ejected;
what tells drives apart (USB serial, volume UUID). All devices are made up."""
import logging
import os
import threading
import types

import pytest
from fakes import RTL515_XML, device_session, in_language, replace_in_window
from fakes import window as stand_in
from gio_fake import answer_as_gio
from test_detection import (  # noqa: F401 - the fixture
    DRIVE_SERIAL,
    FakeDriveMount,
    FakeMonitor,
    FakeVolume,
    drive_folder,
    drives,
    ejects_at_once,
    monitor_with,
    usb_drive,
)

gio_storage = pytest.importorskip("openexpress.device.gio_storage")

FR55 = "0f1d"


class UnmountedVolume(FakeVolume):
    """Like the volume of a drive that is not mounted: mounting it (Gio.Volume.mount) answers
    from the main loop, and then it has a mount, at `folder`."""

    def __init__(self, unix_device, folder, name="GARMIN", uuid=None):
        super().__init__(None, unix_device, name, uuid)
        self.folder, self.mounted_at, self.asked, self.refusal = folder, None, 0, None

    def get_mount(self):
        return self.mounted_at

    def mount(self, flags, operation, cancellable, callback):
        self.asked += 1
        answer_as_gio(lambda: callback(self, "mounted"))

    def mount_finish(self, _result):
        if self.refusal:
            raise gio_storage.GLib.Error.new_literal(gio_storage.Gio.io_error_quark(),
                                                     self.refusal,
                                                     gio_storage.Gio.IOErrorEnum.FAILED)
        self.mounted_at = FakeDriveMount(self.folder, self.unix_device)
        return True


def _sized(drives, unix_device, sectors):
    """The size of the block device as the kernel tells it (512-byte sectors; 0: no medium)."""
    name = unix_device.removeprefix("/dev/")
    (drives.block / name / "size").write_text(f"{sectors}\n")


def _on_usb(drives, monkeypatch, port="1-4"):
    """/sys/bus/usb/devices with the USB device of the drive (as the kernel links it)."""
    root = drives.block.parent.parent / "bus" / "usb" / "devices"
    root.mkdir(parents=True, exist_ok=True)
    (root / port).symlink_to(os.path.relpath(drives.hub / port, root))
    monkeypatch.setattr(gio_storage, "SYSFS_USB", root)


def _monitor(monkeypatch, mounts=(), volumes=()):
    monkeypatch.setattr(gio_storage.Gio.VolumeMonitor, "get",
                        staticmethod(lambda: FakeMonitor(mounts=list(mounts),
                                                         volumes=list(volumes))))


def _unmounted(drives, monkeypatch, sectors=7_800_000, vendor="091e", serial=DRIVE_SERIAL,
               uuid=None, product=FR55, volume_class=None):
    unix = usb_drive(drives, vendor=vendor, product=product, serial=serial)
    _sized(drives, unix, sectors)
    folder = drive_folder(drives)
    volume = (volume_class or UnmountedVolume)(unix, folder, uuid=uuid)
    _monitor(monkeypatch, volumes=[volume])
    return volume, folder


# --- the list -----------------------------------------------------------------------------------


def test_an_unmounted_garmin_drive_is_listed_to_be_mounted(drives, monkeypatch, caplog):
    from openexpress.gui.start_window import choice_subtitle

    volume, _folder = _unmounted(drives, monkeypatch)
    with caplog.at_level(logging.INFO, logger=gio_storage.log.name):
        (found,) = gio_storage.find_ums_devices()
    assert (found.kind, found.mounted, found.volume, found.usb.usb_id) == (
        "ums", False, volume, "091e:0f1d")
    assert str(drives.media) not in found.uri and "/dev/" in found.uri  # a key, not a path
    assert ("device: a Garmin drive (USB 091e:0f1d) is not mounted, listed to be mounted"
            in caplog.messages)
    summary = gio_storage.probe(found)
    assert summary.reason == gio_storage.NOT_MOUNTED
    assert choice_subtitle(summary) == "Not mounted; choose it to open it"


def test_its_tile_is_connected_with_the_chip_usb_drive(drives, monkeypatch):
    from openexpress import devicelist
    from openexpress.gui import start

    _unmounted(drives, monkeypatch)
    (found,) = gio_storage.find_ums_devices()
    (tile,) = devicelist.tiles([gio_storage.probe(found)], {}, None, False)
    assert tile.connected and tile.kind == "ums"
    assert [words for words, _s, _t in start.chips(tile)] == ["USB drive"]


def test_a_remembered_drive_gets_its_name_from_the_record(drives, monkeypatch):
    """Not mounted, nothing of it is read: its USB product, kept when it was last opened,
    names it (only when one remembered drive has that product); its entry is not listed
    again as remembered."""
    from openexpress import devicelist, known_devices

    known_devices.remember(3000000055, "Forerunner 55", "006-B3869-00", "11.03", "ums",
                           usb_product=FR55)
    _unmounted(drives, monkeypatch)
    (found,) = gio_storage.find_ums_devices()
    tiles = devicelist.tiles([gio_storage.probe(found)], known_devices.load(), None, False)
    assert [(t.description, t.connected, t.kind) for t in tiles] == [
        ("Forerunner 55", True, "ums")]
    known_devices.remember(3000000056, "Forerunner 55", "006-B3869-00", "11.03", "ums",
                           usb_product=FR55)  # two of them: which one is not known
    tiles = devicelist.tiles([gio_storage.probe(found)], known_devices.load(), None, False)
    assert [t.description for t in tiles if t.connected] == [""]


def test_the_usb_product_of_a_drive_is_kept_when_it_is_seen():
    from openexpress import known_devices

    known_devices.seen(3000000055, "Forerunner 55", "006-B3869-00", "11.03", "ums",
                       usb_product=FR55)
    assert known_devices.load()[3000000055].usb_product == FR55
    known_devices.seen(3000000055, "Forerunner 55", "006-B3869-00", "11.04", "ums")
    assert known_devices.load()[3000000055].usb_product == FR55  # kept


# --- choosing it --------------------------------------------------------------------------------


def test_choosing_it_mounts_it_and_opens_the_drive(drives, monkeypatch):
    from openexpress import service

    volume, folder = _unmounted(drives, monkeypatch)
    (found,) = gio_storage.find_ums_devices()
    storage = service._open_found(found)
    assert volume.asked == 1
    assert storage.mass_storage and storage.root == folder
    assert storage.read("GARMIN/GarminDevice.xml") == RTL515_XML.encode()
    assert storage.usb_id == "091e:0f1d"


class ShownLater(UnmountedVolume):
    """As the volume of a drive the system mounts: its mount is shown once the volume monitor
    has its signal, which the window's thread handles, while the answer to the mount goes to
    the thread that waits for it. Here it is shown
    0.3 s after the answer."""

    def mount_finish(self, _result):
        shown = FakeDriveMount(self.folder, self.unix_device)
        self.later = threading.Timer(0.3, lambda: setattr(self, "mounted_at", shown))
        self.later.start()
        return True


def test_a_mounted_drive_is_waited_for_until_the_monitor_shows_it(drives, monkeypatch):
    from openexpress import service

    volume, folder = _unmounted(drives, monkeypatch, volume_class=ShownLater)
    (found,) = gio_storage.find_ums_devices()
    try:
        storage = service._open_found(found)
    finally:
        volume.later.join(5)
    assert storage.mass_storage and storage.root == folder


def test_a_mount_refused_says_so(drives, monkeypatch):
    from openexpress import service
    from openexpress.device.storage import DeviceError

    volume, _folder = _unmounted(drives, monkeypatch)
    volume.refusal = "Not authorized to perform operation"
    (found,) = gio_storage.find_ums_devices()
    with pytest.raises(DeviceError, match="Cannot mount the device"):
        service._open_found(found)


def test_one_unmounted_drive_alone_gives_its_tile_not_a_mount(drives, monkeypatch):
    """The window's detection: the drive is not mounted behind the user's back (the window
    opens by itself only the one device that is mounted); it is a tile to choose."""
    from openexpress.gui.detection import DeviceChoices, detect_devices

    volume, _folder = _unmounted(drives, monkeypatch)
    _on_usb(drives, monkeypatch)  # still on USB: its tile stays
    result = detect_devices()
    assert isinstance(result, DeviceChoices) and volume.asked == 0
    (summary,) = result.summaries
    assert summary.reason == gio_storage.NOT_MOUNTED and summary.found.kind == "ums"


def test_the_command_line_does_not_mount_it_either(drives, monkeypatch):
    from openexpress import service

    volume, _folder = _unmounted(drives, monkeypatch)
    monkeypatch.setattr(gio_storage, "usb_state", lambda: gio_storage.MASS_STORAGE)
    with pytest.raises(gio_storage.NotThereYet):
        service.open_device_or_drive()
    assert volume.asked == 0


# --- what is not listed -------------------------------------------------------------------------


def test_a_drive_without_a_medium_is_not_listed_and_said_in_the_log(drives, monkeypatch, caplog):
    """Removed safely: the Garmin device turns its drive off; only a replug helps, as the
    notice says."""
    _unmounted(drives, monkeypatch, sectors=0)
    with caplog.at_level(logging.INFO, logger=gio_storage.log.name):
        assert gio_storage.find_ums_devices() == []
    assert ("device: a Garmin drive (USB 091e:0f1d) has no medium (removed safely?), not "
            "listed: unplug it and plug it in again" in caplog.messages)


def test_a_device_in_mass_storage_mode_without_a_volume_is_said_in_the_log(drives, monkeypatch,
                                                                         caplog):
    usb_drive(drives, product=FR55)
    _on_usb(drives, monkeypatch)
    _monitor(monkeypatch)  # no volume of it
    with caplog.at_level(logging.INFO, logger=gio_storage.log.name):
        assert gio_storage.find_ums_devices() == []
    assert ("device: a Garmin device in mass storage mode (USB 091e:0f1d) without a drive: "
            "unplug it and plug it in again" in caplog.messages)


def test_a_volume_of_another_vendor_is_not_listed(drives, monkeypatch):
    _unmounted(drives, monkeypatch, vendor="0781")
    assert gio_storage.find_ums_devices() == []


def test_a_drive_ejected_by_openexpress_is_not_listed(drives, monkeypatch):
    _volume, _folder = _unmounted(drives, monkeypatch)
    _on_usb(drives, monkeypatch)
    gio_storage.note_ejected(gio_storage.GarminUsb(FR55, 1, 12))
    assert gio_storage.find_ums_devices() == []


def test_the_volume_of_a_mounted_drive_is_listed_once(drives, monkeypatch):
    unix = usb_drive(drives, product=FR55)
    _sized(drives, unix, 7_800_000)
    mount = FakeDriveMount(drive_folder(drives), unix)
    _monitor(monkeypatch, mounts=[mount], volumes=[mount.volume])
    (found,) = gio_storage.find_ums_devices()
    assert found.mounted


def test_without_gvfs_nothing_changes(drives, monkeypatch):
    """No gvfs: Gio knows no volumes, only what is mounted; a mounted drive is still found."""
    unix = usb_drive(drives, product=FR55)
    _sized(drives, unix, 7_800_000)
    _monitor(monkeypatch)
    assert gio_storage.find_ums_devices() == []
    mount = FakeDriveMount(drive_folder(drives), unix)
    _monitor(monkeypatch, mounts=[mount])
    assert [d.mounted for d in gio_storage.find_ums_devices()] == [True]


# --- the window looks for it when it comes ------------------------------------------------------


def test_a_device_in_mass_storage_mode_coming_brings_a_detection(drives, monkeypatch):
    """No mount event comes for a drive that the system does not mount: the window's look at
    USB finds it in mass storage mode and detects once."""
    from gi.repository import GLib
    from test_detection import FakeStartPage

    from openexpress.gui.app import MainWindow
    from openexpress.gui.navigation import Cause

    usb_drive(drives, product=FR55)
    _on_usb(drives, monkeypatch)
    _monitor(monkeypatch)
    detected = []
    page = stand_in(
        session=None, busy=False, _usb_state=gio_storage.ABSENT, _usb_since=0.0, _usb_title="",
        _usb_notice=MainWindow._usb_notice, _update_actions=lambda: None,
        refresh_device=lambda **kw: detected.append(kw.get("cause")), start=FakeStartPage(),
        sections={"watch": types.SimpleNamespace(set_empty=lambda *notice, icon=None: None)})
    monkeypatch.setattr(GLib, "timeout_add", lambda ms, fn: fn())
    MainWindow._poll_usb(page)
    MainWindow._poll_usb(page)
    assert detected == [Cause.PLUGGED]  # once


# --- two block devices of one device (a Forerunner 55 just plugged in) --------------------
#
# lsblk on a computer with such a drive: `sdc 0B` (an empty slot) and `sdd GARMIN 25.3M`, both of
# the one USB device. Its drive is sdd: one tile, the empty slot gives neither a tile, nor a
# line that its drive has no medium, nor that it has no drive.

FR55_SECTORS = 51_814  # 25.3 MiB in 512-byte sectors


def _two_slots(drives, monkeypatch, volumes):
    """The Forerunner 55 as the kernel shows it: one USB device, one mass storage interface,
    two SCSI disks below it (no partitions: the label is on the disk); sdc without a medium,
    sdd with the drive. `volumes`: which of them gvfs gives a volume, in this order."""
    from test_detection import _block

    usb_drive(drives, product=FR55, disk="sdc", partition=None)
    _sized(drives, "/dev/sdc", 0)
    interface = drives.hub / "1-4" / "1-4:1.0"
    _block(drives, interface / "host6" / "target6:0:0" / "6:0:0:1", "sdd", None)
    _sized(drives, "/dev/sdd", FR55_SECTORS)
    _on_usb(drives, monkeypatch)
    folder = drive_folder(drives)
    made = {name: UnmountedVolume(f"/dev/{name}", folder) for name in volumes}
    _monitor(monkeypatch, volumes=list(made.values()))
    return made


@pytest.mark.parametrize("volumes", [("sdd",), ("sdc", "sdd"), ("sdd", "sdc")])
def test_an_empty_slot_beside_the_drive_gives_no_tile_and_no_warning(drives, monkeypatch, caplog,
                                                                      volumes):
    from openexpress import devicelist
    from openexpress.gui import start

    _two_slots(drives, monkeypatch, volumes)
    with caplog.at_level(logging.INFO, logger=gio_storage.log.name):
        (found,) = gio_storage.find_ums_devices()
    assert (found.uri, found.mounted, found.kind) == ("ums-volume:/dev/sdd", False, "ums")
    said = [m for m in caplog.messages if "Garmin" in m]
    assert said == [("device: a Garmin drive (USB 091e:0f1d) is not mounted, listed to be "
                     "mounted")]
    (tile,) = devicelist.tiles([gio_storage.probe(found)], {}, None, False)
    assert [words for words, _s, _t in start.chips(tile)] == ["USB drive"]


def test_chosen_it_mounts_the_slot_with_the_drive(drives, monkeypatch):
    from openexpress import service

    made = _two_slots(drives, monkeypatch, ("sdc", "sdd"))
    (found,) = gio_storage.find_ums_devices()
    storage = service._open_found(found)
    assert (made["sdc"].asked, made["sdd"].asked) == (0, 1)
    assert storage.read("GARMIN/GarminDevice.xml") == RTL515_XML.encode()


def test_the_window_lists_it_once(drives, monkeypatch):
    from openexpress.gui.detection import DeviceChoices, detect_devices

    _two_slots(drives, monkeypatch, ("sdc", "sdd"))
    result = detect_devices()
    assert isinstance(result, DeviceChoices)
    (summary,) = result.summaries
    assert summary.found.uri == "ums-volume:/dev/sdd"


def test_both_slots_without_a_medium_say_it_once(drives, monkeypatch, caplog):
    """Removed safely: the device turns its drive off, both slots are empty: one line, as
    for one slot, and no line that it has no drive."""
    _two_slots(drives, monkeypatch, ("sdc", "sdd"))
    _sized(drives, "/dev/sdd", 0)
    with caplog.at_level(logging.INFO, logger=gio_storage.log.name):
        assert gio_storage.find_ums_devices() == []
    assert [m for m in caplog.messages if "Garmin" in m] == [
        ("device: a Garmin drive (USB 091e:0f1d) has no medium (removed safely?), not listed: "
         "unplug it and plug it in again")]


# --- state (b): the drive removed safely -------------------------------------------------
#
# After "safely remove" the Forerunner 55 keeps its mass storage interface; its drive (sdd)
# is gone and the empty slot (sdc, 0 B) stays. The window says it is a USB drive that is not
# mounted, to be plugged in again - never that the device is still starting.


def _removed_safely(drives, monkeypatch):
    usb_drive(drives, product=FR55, disk="sdc", partition=None)
    _sized(drives, "/dev/sdc", 0)
    _on_usb(drives, monkeypatch)
    _monitor(monkeypatch)  # no volume: nothing to mount


def test_removed_safely_the_usb_state_is_a_drive(drives, monkeypatch, caplog):
    _removed_safely(drives, monkeypatch)
    assert gio_storage.usb_state() == gio_storage.MASS_STORAGE
    with caplog.at_level(logging.INFO, logger=gio_storage.log.name):
        assert gio_storage.find_ums_devices() == []
    assert ("device: a Garmin device in mass storage mode (USB 091e:0f1d) without a drive: "
            "unplug it and plug it in again" in caplog.messages)


@pytest.mark.parametrize("waited_s", [0.0, 50.0, 600.0])
def test_removed_safely_the_window_says_drive_not_starting(drives, monkeypatch, waited_s):
    from openexpress.gui.app import MainWindow

    _removed_safely(drives, monkeypatch)
    title, text, busy = MainWindow._usb_notice(gio_storage.usb_state(), waited_s)
    assert (title, busy) == ("USB Drive", False)
    assert text == gio_storage.drive_not_mounted_text()
    assert "drive is not mounted" in text and "plug it in again" in text
    assert "starting" not in title + text


def test_removed_safely_the_command_line_says_the_same(drives, monkeypatch):
    from openexpress import service

    _removed_safely(drives, monkeypatch)
    with pytest.raises(gio_storage.NotThereYet) as refused:
        service.open_device_or_drive()
    assert str(refused.value) == gio_storage.drive_not_mounted_text()


# --- state (b) as it is: after it was ejected, the watch is on USB as 091e:0003 ------------
#
# lsusb on a computer with this watch: after "safely remove" the Forerunner 55 is 091e:0003, and
# 091e:0f1d once plugged in again. At the place on USB where a Garmin drive was in this run,
# 091e:0003 is that watch in its Garmin USB mode (Garmin's own protocol, which openExpress does
# not use), not a drive switched off: the window and the command line say so at once. A
# 091e:0003 without that (an MTP watch starting) is still a device starting.

DRIVE_OFF_TEXT = ("After it was ejected, the watch switched to its Garmin USB mode, which "
                  "openExpress does not use. Unplug the cable and plug it in again.")


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


def _reenumerated(drives, product="0003", port="1-4", devnum=13, cls="ff"):
    """The device at `port` gone and back as `product` (a new device number), as the kernel
    shows it: one interface of class `cls`, no drive."""
    import shutil

    from test_detection import usb_device

    shutil.rmtree(drives.hub / port, ignore_errors=True)
    usb = usb_device(drives.hub, port, 1, devnum, "091e", product)
    (usb / f"{port}:1.0").mkdir()
    (usb / f"{port}:1.0" / "bInterfaceClass").write_text(f"{cls}\n")


def _gone(drives, port="1-4"):
    import shutil

    shutil.rmtree(drives.hub / port)


def _fr55_drive(drives, monkeypatch):
    """The Forerunner 55 as a drive (sdd with a medium), listed once as the window lists it."""
    _two_slots(drives, monkeypatch, ("sdd",))
    assert [d.uri for d in gio_storage.find_ums_devices()] == ["ums-volume:/dev/sdd"]


def test_ejected_the_watch_comes_back_as_0003_and_the_window_says_it_is_in_garmin_usb_mode(
        drives, monkeypatch, caplog):
    from openexpress.gui.app import MainWindow

    _fr55_drive(drives, monkeypatch)
    assert gio_storage.usb_state() == gio_storage.MASS_STORAGE
    _reenumerated(drives)
    with caplog.at_level(logging.INFO, logger=gio_storage.log.name):
        assert gio_storage.usb_state() == gio_storage.DRIVE_OFF
        assert gio_storage.usb_state() == gio_storage.DRIVE_OFF
    assert [m for m in caplog.messages if "0003" in m] == [
        ("USB: a Garmin device 091e:0003 where a Garmin drive was: in its Garmin USB mode "
         "after its drive was ejected, to be plugged in again")]
    for waited_s in (0.0, 16.0, 50.0):
        assert MainWindow._usb_notice(gio_storage.usb_state(), waited_s) == (
            "USB Drive", DRIVE_OFF_TEXT, False)


def test_ejected_the_command_line_says_it_at_once(drives, monkeypatch):
    from openexpress import service

    _fr55_drive(drives, monkeypatch)
    _reenumerated(drives)

    def sleep(_s):
        pytest.fail("waited for a watch in its Garmin USB mode")

    with pytest.raises(gio_storage.MassStorageNotice) as said:
        gio_storage.open_device_storage(wait=True, sleep=sleep)
    assert str(said.value) == DRIVE_OFF_TEXT
    with pytest.raises(gio_storage.MassStorageNotice) as said:
        service.open_device_or_drive(wait=False)
    assert str(said.value) == DRIVE_OFF_TEXT


def test_a_drive_unmounted_while_open_is_known_by_its_place(drives, monkeypatch):
    """The window does not look at USB while a device is open: the drive's own unmount (or
    eject) says where it was, before the device comes back as 091e:0003."""
    unix = usb_drive(drives, product=FR55)
    _sized(drives, unix, FR55_SECTORS)
    _on_usb(drives, monkeypatch)
    _monitor(monkeypatch)
    gio_storage.note_drive_place(gio_storage.GarminUsb(FR55, 1, 12))
    _reenumerated(drives)
    assert gio_storage.usb_state() == gio_storage.DRIVE_OFF


def test_the_window_notes_the_place_of_the_open_drive_it_sees_unmounted(drives, monkeypatch):
    from openexpress.gui.app import MainWindow

    unix = usb_drive(drives, product=FR55)
    _sized(drives, unix, FR55_SECTORS)
    _on_usb(drives, monkeypatch)
    _monitor(monkeypatch)
    folder = drive_folder(drives)
    mount = FakeDriveMount(folder, unix)
    shown = []
    storage = types.SimpleNamespace(label=folder.as_uri() + "/", device_uri=folder.as_uri(),
                                    usb=gio_storage.GarminUsb(FR55, 1, 12))
    win = stand_in(
        session=device_session(storage=storage, mass_storage=True,
                                      device=types.SimpleNamespace(unit_id=3000000055)),
        connected=None, show_no_device=lambda: shown.append(1))
    MainWindow._on_mount_removed(win, None, mount)
    assert shown == [1] and win.session is None
    _reenumerated(drives)
    assert gio_storage.usb_state() == gio_storage.DRIVE_OFF


def test_0003_without_a_drive_before_is_a_device_starting(drives, monkeypatch, caplog):
    """091e:0003 with no drive there before (an MTP watch before its normal mode): "The device is
    starting…"; after 25 s (past the about 19 s of a fēnix 8 starting) the page adds that it may
    be plugged in again, after the wait it is not ready."""
    from openexpress.gui.app import MainWindow
    from openexpress.gui.detection import REPLUG_HINT

    _on_usb(drives, monkeypatch, port="1-8")
    _reenumerated(drives, port="1-8")
    with caplog.at_level(logging.INFO, logger=gio_storage.log.name):
        assert gio_storage.usb_state() == gio_storage.STARTING
    assert [m for m in caplog.messages if "0003" in m] == [
        "USB: a Garmin device 091e:0003: in its transitional mode, starting"]
    starting = "This takes a moment after the cable is plugged in"
    for waited_s in (5.0, 19.0, 24.9):
        assert MainWindow._usb_notice(gio_storage.STARTING, waited_s) == (
            "Device Starting…", starting, True)
    assert MainWindow._usb_notice(gio_storage.STARTING, 25.0) == (
        "Device Starting…", f"{starting}. {REPLUG_HINT}", True)
    assert MainWindow._usb_notice(gio_storage.STARTING, 50.0) == (
        "Device Not Ready", gio_storage.not_ready_text(gio_storage.STARTING), False)


def test_a_device_in_its_normal_mode_at_that_place_forgets_the_drive(drives, monkeypatch):
    _fr55_drive(drives, monkeypatch)
    gio_storage.usb_state()
    _reenumerated(drives, product="4fdd")  # another watch there, over MTP
    assert gio_storage.usb_state() == gio_storage.PRESENT
    _reenumerated(drives, devnum=14)
    assert gio_storage.usb_state() == gio_storage.STARTING


def test_unplugged_for_longer_than_a_moment_forgets_the_drive(drives, monkeypatch):
    clock = Clock()
    _fr55_drive(drives, monkeypatch)
    gio_storage.usb_state(clock=clock)
    _gone(drives)
    assert gio_storage.usb_state(clock=clock) == gio_storage.ABSENT
    clock.now += 2  # off the bus a moment between its two modes: still the drive's place
    _reenumerated(drives)
    assert gio_storage.usb_state(clock=clock) == gio_storage.DRIVE_OFF
    _gone(drives)
    gio_storage.usb_state(clock=clock)
    clock.now += gio_storage.USB_GAP_S + 1  # unplugged
    gio_storage.usb_state(clock=clock)
    _reenumerated(drives, devnum=15)
    assert gio_storage.usb_state(clock=clock) == gio_storage.STARTING


# --- a drive ejected by openExpress: unplugged, or only in its Garmin USB mode ------------------
#
# Its device number changes at each re-enumeration: when it is plugged in again, but also when the
# watch switches to its Garmin USB mode (091e:0003) on the cable, and back. Its place on USB (the
# port) stays: an unplugging is the place left empty for USB_GAP_S, or another device number there
# while openExpress watched it without a break and saw no 091e:0003 meanwhile.

UNPLUGGED = "device: the drive ejected by openExpress was unplugged (USB 091e:0f1d)"


def _ejected_drive(drives, monkeypatch, vendor="091e", product=FR55, serial=DRIVE_SERIAL,
                   **eject):
    """A mounted drive at port 1-4 (device number 12), ejected by openExpress: the Forerunner 55
    unless said otherwise. `serial`: its USB serial (None: it gives none, as a Varia). Returns
    its storage."""
    unix = usb_drive(drives, vendor=vendor, product=product, serial=serial)
    _sized(drives, unix, FR55_SECTORS)
    _on_usb(drives, monkeypatch)
    folder = drive_folder(drives)
    monitor_with(monkeypatch, FakeDriveMount(folder, unix))
    ejects_at_once(monkeypatch)
    usb = gio_storage.GarminUsb(product, 1, 12, serial=serial, vendor=vendor)
    storage = types.SimpleNamespace(device_uri=folder.as_uri(), usb_id=usb.usb_id, usb=usb)
    gio_storage.eject(storage, **eject)
    return storage


def _back_as_a_drive(drives, devnum=14):
    """The watch at port 1-4 again as a drive, under another device number."""
    _reenumerated(drives, product=FR55, devnum=devnum, cls="08")


class _Rootless:
    """A mount that gives no root."""

    def get_root(self):
        return None


def test_a_mount_without_a_root_is_passed_over(drives, monkeypatch):
    """The drive's own mount is found by its address, also behind a mount without a root: it
    is ejected, and the device's state is told by it."""
    unix = usb_drive(drives, product=FR55)
    _sized(drives, unix, FR55_SECTORS)
    _on_usb(drives, monkeypatch)
    folder = drive_folder(drives)
    mount = FakeDriveMount(folder, unix)
    monitor_with(monkeypatch, _Rootless(), mount)
    files = types.SimpleNamespace(exists=lambda path: True)
    assert gio_storage._device_state(folder.as_uri(), files) == gio_storage.MOUNTED
    ejects_at_once(monkeypatch)
    usb = gio_storage.GarminUsb(FR55, 1, 12, serial=DRIVE_SERIAL)
    gio_storage.eject(types.SimpleNamespace(device_uri=folder.as_uri() + "/", usb=usb))
    assert mount.ejected == 1 and gio_storage.ejected_by_us(usb)
    monitor_with(monkeypatch, _Rootless())
    assert gio_storage._device_state(folder.as_uri(), files) == gio_storage.UNMOUNTED
    with pytest.raises(gio_storage.DriveNotMounted):
        gio_storage.eject(types.SimpleNamespace(device_uri=folder.as_uri(), usb=usb))
    for mounts in ((), (_Rootless(),)):
        monitor_with(monkeypatch, *mounts)
        with pytest.raises(gio_storage.DeviceError, match=r"^The device is not mounted\.$"):
            gio_storage._unmount(folder.as_uri())


def test_in_its_garmin_usb_mode_on_the_cable_the_ejected_drive_is_not_unplugged(
        drives, monkeypatch, caplog):
    _ejected_drive(drives, monkeypatch)
    with caplog.at_level(logging.INFO, logger=gio_storage.log.name):
        _reenumerated(drives)  # 091e:0003, device number 13
        for _look in range(3):
            assert gio_storage.ejected_drive_waits()  # the cable is still in
    assert UNPLUGGED not in caplog.messages


def test_its_place_empty_for_a_while_is_an_unplugging(drives, monkeypatch, caplog):
    clock, unplugged = Clock(), []
    _ejected_drive(drives, monkeypatch, on_unplugged=lambda: unplugged.append(1))
    _gone(drives)
    with caplog.at_level(logging.INFO, logger=gio_storage.log.name):
        assert gio_storage.ejected_drive_waits(clock=clock)
        clock.now += 2
        assert gio_storage.ejected_drive_waits(clock=clock) and unplugged == []
        clock.now += gio_storage.USB_GAP_S
        assert not gio_storage.ejected_drive_waits(clock=clock)
    assert unplugged == [1] and caplog.messages.count(UNPLUGGED) == 1


def test_another_device_number_at_its_place_while_watched_is_an_unplugging(drives, monkeypatch,
                                                                          caplog):
    """The cable out and in again within USB_GAP_S, no 091e:0003 between."""
    clock, unplugged = Clock(), []
    _ejected_drive(drives, monkeypatch, on_unplugged=lambda: unplugged.append(1))
    assert gio_storage.ejected_drive_waits(clock=clock)
    _gone(drives)
    clock.now += 2
    assert gio_storage.ejected_drive_waits(clock=clock)
    _back_as_a_drive(drives)
    clock.now += 2
    with caplog.at_level(logging.INFO, logger=gio_storage.log.name):
        assert not gio_storage.ejected_drive_waits(clock=clock)
    assert unplugged == [1]
    assert ("device: the drive ejected by openExpress was unplugged and plugged in again "
            "(USB 091e:0f1d)") in caplog.messages


def test_back_as_a_drive_after_its_garmin_usb_mode_is_no_unplugging(drives, monkeypatch, caplog):
    clock, unplugged = Clock(), []
    _ejected_drive(drives, monkeypatch, on_unplugged=lambda: unplugged.append(1))
    _reenumerated(drives)
    assert gio_storage.ejected_drive_waits(clock=clock)
    clock.now += 2
    _back_as_a_drive(drives)
    with caplog.at_level(logging.INFO, logger=gio_storage.log.name):
        assert not gio_storage.ejected_drive_waits(clock=clock)  # a drive again: ours no more
    assert unplugged == [] and UNPLUGGED not in caplog.messages


def test_not_watched_without_a_break_another_device_number_is_no_unplugging(drives, monkeypatch):
    """Between two looks more than USB_GAP_S: what happened meanwhile is not known."""
    clock, unplugged = Clock(), []
    _ejected_drive(drives, monkeypatch, on_unplugged=lambda: unplugged.append(1))
    assert gio_storage.ejected_drive_waits(clock=clock)
    _back_as_a_drive(drives)
    clock.now += gio_storage.USB_GAP_S + 1
    assert not gio_storage.ejected_drive_waits(clock=clock)
    assert unplugged == []


# --- the cable out and in again within a moment after an eject ----------------------------------
#
# Faster than USB_GAP_S, at the same port or at another: the drive opens as at any plugging in,
# at once, and the window says nothing of an ejected drive. It was unplugged: the eject is over.

OTHER_SERIAL = "0000abcdef78"  # made up: another watch of the same model


def _plugged_in(drives, monkeypatch, port, vendor="091e", product=FR55, serial=DRIVE_SERIAL):
    """The drive plugged in at `port` under a new device number (14) and a new block device,
    and mounted by the system in the same folder."""
    if not (gio_storage.SYSFS_USB / port).is_symlink():
        _on_usb(drives, monkeypatch, port)
    unix = usb_drive(drives, vendor=vendor, product=product, port=port, devnum=14, disk="sdc",
                     partition="sdc1", serial=serial)
    monitor_with(monkeypatch, FakeDriveMount(drives.media / "GARMIN", unix))


def _what_the_window_sees():
    """(the title of the window's notice, the address of the drive opened) right after the
    drive is mounted: what it says while it opens the drive, and what it opens."""
    from openexpress import service
    from openexpress.gui.app import MainWindow

    title = MainWindow._usb_notice(gio_storage.usb_state(), 0.0)[0]
    return title, service.open_device_or_drive(wait=False).usb.address


@pytest.mark.parametrize("looked_meanwhile", [True, False])
def test_plugged_in_again_at_its_port_within_a_moment_it_opens_at_once(
        drives, monkeypatch, caplog, looked_meanwhile):
    unplugged = []
    _ejected_drive(drives, monkeypatch, on_unplugged=lambda: unplugged.append(1))
    assert gio_storage.ejected_drive_waits()
    _gone(drives)
    if looked_meanwhile:  # the window looks every few seconds: maybe not between the two
        assert gio_storage.ejected_drive_waits()
    _plugged_in(drives, monkeypatch, "1-4")
    with caplog.at_level(logging.INFO, logger=gio_storage.log.name):
        title, opened = _what_the_window_sees()
    assert (title, opened) == ("USB Drive", 14)
    assert not gio_storage.ejected_drive_waits() and unplugged == [1]
    assert ("device: the drive ejected by openExpress was unplugged and plugged in again "
            "(USB 091e:0f1d)") in caplog.messages


@pytest.mark.parametrize("serial", [DRIVE_SERIAL, None], ids=["its serial", "no serial"])
def test_plugged_in_at_another_port_within_a_moment_it_opens_at_once(drives, monkeypatch,
                                                                      caplog, serial):
    """Known by its USB serial; one that gives none (a Varia) by its product."""
    unplugged = []
    _ejected_drive(drives, monkeypatch, serial=serial, on_unplugged=lambda: unplugged.append(1))
    _gone(drives)
    assert gio_storage.ejected_drive_waits()  # off USB for a moment: not unplugged yet
    _plugged_in(drives, monkeypatch, "1-2", serial=serial)
    with caplog.at_level(logging.INFO, logger=gio_storage.log.name):
        title, opened = _what_the_window_sees()
    assert (title, opened) == ("USB Drive", 14)
    assert not gio_storage.ejected_drive_waits() and unplugged == [1]
    assert ("device: the drive ejected by openExpress was unplugged and plugged in at another "
            "port (USB 091e:0f1d)") in caplog.messages


def test_another_watch_of_its_model_at_another_port_is_not_the_ejected_one(drives, monkeypatch,
                                                                         caplog):
    unplugged = []
    _ejected_drive(drives, monkeypatch, on_unplugged=lambda: unplugged.append(1))
    _gone(drives)
    assert gio_storage.ejected_drive_waits()
    _plugged_in(drives, monkeypatch, "1-2", serial=OTHER_SERIAL)
    with caplog.at_level(logging.INFO, logger=gio_storage.log.name):
        _title, opened = _what_the_window_sees()
        assert opened == 14  # the other one opens
        assert gio_storage.ejected_drive_waits() and unplugged == []
    assert not [m for m in caplog.messages if "ejected by openExpress was" in m]


@pytest.mark.parametrize("port, said", [("1-4", "was unplugged and plugged in again"),
                                        ("1-2", "was unplugged and plugged in at another port")],
                         ids=["its port", "another port"])
def test_the_pendrive_for_testing_is_seen_back_as_a_watch_is(drives, monkeypatch, caplog, port,
                                                             said):
    """The drive named in TEST_DRIVE_ENV (of another vendor) stands in for a watch: plugged in
    again within a moment, it is seen as a watch is."""
    monkeypatch.setenv(gio_storage.TEST_DRIVE_ENV, "0781:55a9")
    unplugged = []
    _ejected_drive(drives, monkeypatch, vendor="0781", product="55a9",
                   on_unplugged=lambda: unplugged.append(1))
    _gone(drives)
    assert gio_storage.ejected_drive_waits()
    _plugged_in(drives, monkeypatch, port, vendor="0781", product="55a9")
    with caplog.at_level(logging.INFO, logger=gio_storage.log.name):
        _title, opened = _what_the_window_sees()
    assert opened == 14
    assert not gio_storage.ejected_drive_waits() and unplugged == [1]
    assert f"device: the drive ejected by openExpress {said} (USB 0781:55a9)" in caplog.messages


DRIVE_OFF_UPDATE_TEXT = ("After it was ejected, the watch switched to its Garmin USB mode. Unplug "
                         "the cable and leave the device unplugged so it can install the update.")


def test_in_its_garmin_usb_mode_with_an_update_waiting_it_is_to_stay_unplugged(drives,
                                                                               monkeypatch):
    from openexpress import service
    from openexpress.gui.app import MainWindow

    _ejected_drive(drives, monkeypatch, update_waits=True)
    _reenumerated(drives)
    assert gio_storage.usb_state() == gio_storage.DRIVE_OFF
    assert MainWindow._usb_notice(gio_storage.DRIVE_OFF, 0.0) == (
        "USB Drive", DRIVE_OFF_UPDATE_TEXT, False)
    with pytest.raises(gio_storage.MassStorageNotice) as said:
        service.open_device_or_drive(wait=False)
    assert str(said.value) == DRIVE_OFF_UPDATE_TEXT


def test_the_words_after_an_eject_with_an_update_waiting_in_polish():
    with in_language("pl"):
        ejected = gio_storage.ejected_text(update_waits=True)
        off = gio_storage.drive_off_text(update_waits=True)
    assert ejected == ("Urządzenie zostało wysunięte. Odłącz kabel i\u00a0zostaw urządzenie "
                       "odłączone, "
                       "aby mogło zainstalować aktualizację.")
    assert off == ("Po wysunięciu zegarek przeszedł w\u00a0tryb Garmin USB. Odłącz kabel "
                   "i\u00a0zostaw urządzenie odłączone, aby mogło zainstalować aktualizację.")


def test_the_words_in_polish():
    with in_language("pl"):
        said = gio_storage.drive_off_text()
    assert said == ("Po wysunięciu zegarek przeszedł w\u00a0tryb Garmin USB, z\u00a0którego "
                    "openExpress nie korzysta. Odłącz kabel i\u00a0podłącz go ponownie.")


# --- chosen from the start page: the others stay connected (GNOME) --------------------------
#
# On GNOME: a Varia ejected in Files, its tile "Not mounted; choose it to open it" chosen,
# mounted and opened; back on the start page the fēnix and the Edge (still on USB) stay
# connected, not under "Remembered". Its entry has no details, nor the address it has once
# mounted, so the open device would be none of the entries and the list dropped
# (keep_if_open): the open device takes the place of its entry instead.

FENIX, EDGE, VARIA = 3000000201, 3000000202, 3000000203


def _three_listed():
    from openexpress.device.gio_storage import DeviceSummary, FoundDevice, GarminUsb

    return [DeviceSummary(FoundDevice("mtp://fenix/", "x", True), "fēnix 8", "006-B4532-00",
                          "23.39", FENIX),
            DeviceSummary(FoundDevice("mtp://edge/", "x", True), "Edge 1050", "006-B4440-00",
                          "33.13", EDGE),
            DeviceSummary(FoundDevice(gio_storage.UNMOUNTED_DRIVE + "/dev/sdb", "GARMIN", False,
                                      kind="ums", usb=GarminUsb("20ee", 1, 12)),
                          reason=gio_storage.NOT_MOUNTED)]


def _varia_session():
    usb = gio_storage.GarminUsb("20ee", 1, 12)
    storage = types.SimpleNamespace(device_uri="file:///run/media/u/GARMIN/",
                                    label="file:///run/media/u/GARMIN/", usb=usb)
    device = types.SimpleNamespace(unit_id=VARIA, description="Varia RTL515",
                                   part_number="006-B3592-03", software_version_str="3.36")
    return device_session(storage=storage, device=device, mass_storage=True)


def _start_window(monkeypatch, listed):
    from fakes import RunNow

    from openexpress import service
    from openexpress.gui import app
    from openexpress.gui.connected import Connected

    session = _varia_session()
    monkeypatch.setattr(service, "open_session", lambda found: session)
    monkeypatch.setattr(service, "check_session", lambda s: s)
    replace_in_window(monkeypatch, "with_space", lambda s: s)
    replace_in_window(monkeypatch, "resolve_account", lambda win: None)
    reread = []
    win = stand_in(
        busy=False, session=None, run_task=RunNow(), toast=lambda text: None,
        in_background=lambda fn, done, failed=None: None,  # the diagnostics, not read here
        connected=Connected(devices=list(listed), choosing=True),
        pages=types.SimpleNamespace(get_visible_child_name=lambda: "overview"),
        _clear_device_pages=lambda: None, show_overview=lambda: None,
        load_section=lambda page: None, _show_device_view=lambda: None,
        navigation=types.SimpleNamespace(get_visible_page=lambda: "start page"),
        _front_device_page=lambda: None,  # opened from the start page
        _reread_connected=lambda: reread.append(getattr(win, "_reread_cause", None)))
    for name in ("open_choice", "show_device", "_is_open", "_start_summaries"):
        setattr(win, name, types.MethodType(getattr(app.MainWindow, name), win))
    return win, reread


def test_a_drive_mounted_from_its_tile_leaves_the_others_connected(monkeypatch):
    from openexpress import devicelist, known_devices
    from openexpress.gui.navigation import Cause

    for unit, name, part, kind in ((FENIX, "fēnix 8", "006-B4532-00", "mtp"),
                                   (EDGE, "Edge 1050", "006-B4440-00", "mtp"),
                                   (VARIA, "Varia RTL515", "006-B3592-03", "ums")):
        known_devices.remember(unit, name, part, "1.00", kind, now=1000.0,
                               usb_product="20ee" if kind == "ums" else None)
    listed = _three_listed()
    win, reread = _start_window(monkeypatch, listed)
    win.open_choice(listed[2].found)  # the tile of the Varia: mounted and opened
    assert win.session is not None
    summaries, _notice = win._start_summaries()  # back on the start page
    tiles = devicelist.tiles(summaries, known_devices.load(), None, False)
    assert sorted(t.description for t in tiles if t.connected) == [
        "Edge 1050", "Varia RTL515", "fēnix 8"]
    assert not [t for t in tiles if not t.connected]  # none of them "remembered"
    # Then the list is read again whole, as Refresh does on the start page.
    assert reread == [Cause.REFRESH_ON_START]
    # And nothing was written as if the others had gone.
    assert {u: k.last_seen for u, k in known_devices.load().items()} == {
        FENIX: 1000.0, EDGE: 1000.0, VARIA: 1000.0}


def test_an_mtp_device_chosen_from_the_list_is_opened_and_the_list_stays(monkeypatch):
    """An MTP device chosen from the list: its entry is the open one (by its unit ID), the list
    stays, and it is not read again."""
    listed = _three_listed()
    win, reread = _start_window(monkeypatch, listed)
    fenix = _varia_session()
    fenix.device.unit_id, fenix.mass_storage = FENIX, False
    from openexpress import service

    monkeypatch.setattr(service, "open_session", lambda found: fenix)
    win.open_choice(listed[0].found)
    summaries, _notice = win._start_summaries()
    assert summaries == listed and reread == []


# --- what tells one drive from another while nothing of it is read ------------------------------
#
# Its USB serial (a fēnix 8's is its unit ID in hexadecimal; a Varia Rearview Radar has none)
# and the UUID of its volume (udisks reads it without mounting: a FAT volume ID).
# Both are as private as the unit ID: never in the log, nor in the report.

DRIVE_ID_SERIAL = "7ZQ1W1FE0001"  # made up; not hexadecimal, so not a unit ID
DRIVE_ID_UUID = "1A2B-3C4D"       # made up, in the form udisks gives a FAT volume ID
VARIA_UNIT = 3000000003       # RTL515_XML


def _mounted(drives, monkeypatch, serial=DRIVE_ID_SERIAL, uuid=DRIVE_ID_UUID):
    mount = FakeDriveMount(drive_folder(drives), usb_drive(drives, serial=serial), uuid=uuid)
    monitor_with(monkeypatch, mount)
    return mount


def test_an_unmounted_drive_has_its_usb_serial_and_the_uuid_of_its_volume(drives, monkeypatch):
    _unmounted(drives, monkeypatch, serial=DRIVE_ID_SERIAL, uuid=DRIVE_ID_UUID)
    (found,) = gio_storage.find_ums_devices()
    assert (found.usb.serial, found.usb.volume_uuid) == (DRIVE_ID_SERIAL, DRIVE_ID_UUID)
    assert DRIVE_ID_SERIAL not in repr(found) and DRIVE_ID_UUID not in repr(found)


def test_a_mounted_drive_has_them_too(drives, monkeypatch):
    mount = _mounted(drives, monkeypatch)
    usb = gio_storage.garmin_ums(mount)
    assert (usb.serial, usb.volume_uuid) == (DRIVE_ID_SERIAL, DRIVE_ID_UUID)
    (found,) = gio_storage.find_ums_devices()
    assert (found.usb.serial, found.usb.volume_uuid) == (DRIVE_ID_SERIAL, DRIVE_ID_UUID)


@pytest.mark.parametrize("uuid", [DRIVE_ID_UUID, None])
def test_a_drive_without_a_usb_serial_has_none(drives, monkeypatch, uuid):
    """A Varia Rearview Radar: no serial in /sys; its volume may have a UUID."""
    _unmounted(drives, monkeypatch, serial=None, uuid=uuid)
    (found,) = gio_storage.find_ums_devices()
    assert (found.usb.serial, found.usb.volume_uuid) == (None, uuid)


def test_they_are_kept_with_the_drive_when_it_is_seen():
    from openexpress import known_devices

    known_devices.seen(VARIA_UNIT, "Varia RTL515", "006-B3592-03", "3.36", "ums",
                       usb_product="20ee", usb_serial=DRIVE_ID_SERIAL, volume_uuid=DRIVE_ID_UUID)
    known = known_devices.load()[VARIA_UNIT]
    assert (known.usb_serial, known.volume_uuid) == (DRIVE_ID_SERIAL, DRIVE_ID_UUID)
    known_devices.seen(VARIA_UNIT, "Varia RTL515", "006-B3592-03", "3.37", "ums")
    known = known_devices.load()[VARIA_UNIT]
    assert (known.usb_serial, known.volume_uuid) == (DRIVE_ID_SERIAL, DRIVE_ID_UUID)  # kept


@pytest.mark.parametrize("value", [123, "", "a b", "x" * 200, ["1A2B-3C4D"]])
def test_a_damaged_serial_or_uuid_in_the_file_is_not_kept(value):
    import json

    from openexpress import known_devices

    known_devices.seen(VARIA_UNIT, "Varia RTL515", "006-B3592-03", "3.36", "ums",
                       usb_product="20ee")
    data = json.loads(known_devices.path().read_text())
    data["devices"][str(VARIA_UNIT)].update(usb_serial=value, volume_uuid=value)
    known_devices.path().write_text(json.dumps(data))
    known = known_devices.load()[VARIA_UNIT]  # the entry stays
    assert (known.usb_serial, known.volume_uuid, known.usb_product) == (None, None, "20ee")


def test_opening_a_drive_keeps_them_and_logs_only_what_they_are(drives, monkeypatch, caplog):
    from openexpress import known_devices, service

    _mounted(drives, monkeypatch)
    (found,) = gio_storage.find_ums_devices()
    with caplog.at_level(logging.INFO):
        service.open_session(found=found)
    known = known_devices.load()[VARIA_UNIT]
    assert (known.usb_product, known.usb_serial, known.volume_uuid) == (
        "20ee", DRIVE_ID_SERIAL, DRIVE_ID_UUID)
    assert ("device: this drive's USB serial is not its unit ID; its volume has a UUID"
            in caplog.messages)


@pytest.mark.parametrize(("serial", "uuid", "line"), [
    (f"{VARIA_UNIT:012x}", None,
     "device: this drive's USB serial is its unit ID in hexadecimal; its volume has no UUID"),
    (None, DRIVE_ID_UUID, "device: this drive has no USB serial; its volume has a UUID"),
])
def test_the_line_of_the_log_says_which_keys_a_drive_gives(drives, monkeypatch, caplog, serial,
                                                            uuid, line):
    from openexpress import service

    _mounted(drives, monkeypatch, serial=serial, uuid=uuid)
    (found,) = gio_storage.find_ums_devices()
    with caplog.at_level(logging.INFO):
        service.open_session(found=found)
    assert line in caplog.messages


def test_the_window_keeps_them_for_a_drive_it_lists(drives, monkeypatch):
    """The list (app._choose) remembers each device read before anything is chosen."""
    from openexpress import known_devices, service
    from openexpress.gui.detection import _choose

    _mounted(drives, monkeypatch)
    (found,) = gio_storage.find_ums_devices()
    monkeypatch.setattr(service, "open_session", lambda found: "opened")
    monkeypatch.setattr(service, "check_session", lambda session: session)
    assert _choose([found]) == "opened"
    known = known_devices.load()[VARIA_UNIT]
    assert (known.usb_serial, known.volume_uuid) == (DRIVE_ID_SERIAL, DRIVE_ID_UUID)


def test_the_command_line_keeps_them_too(drives, monkeypatch, capsys):
    from openexpress import cli, known_devices, service

    _mounted(drives, monkeypatch)
    (found,) = gio_storage.find_ums_devices()
    monkeypatch.setattr(service, "open_device_or_drive",
                        lambda **kw: gio_storage.open_ums_storage(found))
    assert cli.main(["info"]) == 0
    known = known_devices.load()[VARIA_UNIT]
    assert (known.usb_product, known.usb_serial, known.volume_uuid) == (
        "20ee", DRIVE_ID_SERIAL, DRIVE_ID_UUID)


@pytest.mark.parametrize(("serial", "uuid", "line"), [
    (DRIVE_ID_SERIAL, DRIVE_ID_UUID,
     "device: this drive's USB serial is not its unit ID; its volume has a UUID"),
    (f"{VARIA_UNIT:012x}", None,
     "device: this drive's USB serial is its unit ID in hexadecimal; its volume has no UUID"),
    (None, DRIVE_ID_UUID, "device: this drive has no USB serial; its volume has a UUID"),
])
def test_the_command_line_says_which_keys_a_drive_gives_and_none_of_them(
        drives, monkeypatch, log_file, serial, uuid, line):
    """The line of the window, once, in a log that never has the keys nor the unit ID."""
    from openexpress import cli, service

    _mounted(drives, monkeypatch, serial=serial, uuid=uuid)
    (found,) = gio_storage.find_ums_devices()
    monkeypatch.setattr(service, "open_device_or_drive",
                        lambda **kw: gio_storage.open_ums_storage(found))
    assert cli.main(["info"]) == 0
    text = log_file.read_text()
    assert text.count(line) == 1
    for value in (serial, uuid, str(VARIA_UNIT), f"{VARIA_UNIT:x}"):
        assert value is None or value.casefold() not in text.casefold()


def test_they_never_reach_the_log_nor_the_report(drives, monkeypatch, log_file):
    from openexpress import applog, report, service

    _mounted(drives, monkeypatch)
    applog.setup("cli")
    log = logging.getLogger("openexpress.test")
    (found,) = gio_storage.find_ums_devices()  # hidden as soon as they are read
    log.info("listed: %s %s %s", DRIVE_ID_SERIAL, DRIVE_ID_UUID, DRIVE_ID_UUID.lower())
    session = service.open_session(found=found)
    log.info("opened: %s %s", DRIVE_ID_SERIAL.lower(), DRIVE_ID_UUID)
    text = log_file.read_text()
    assert "listed: <serial> <volume> <volume>" in text and "opened: <serial> <volume>" in text
    for value in (DRIVE_ID_SERIAL, DRIVE_ID_UUID):
        assert value.casefold() not in text.casefold()
    words = report.build(session.device, session.storage)
    assert DRIVE_ID_SERIAL not in words and DRIVE_ID_UUID not in words


def test_a_session_hides_them_also_when_they_were_not_read_for_a_list():
    """applog.hide_device with the USB of the drive (service.open_session, the command line)."""
    from conftest import DEVICE_XML

    from openexpress import applog
    from openexpress.device.xmldevice import parse

    usb = gio_storage.GarminUsb("20ee", 1, 12, serial=DRIVE_ID_SERIAL,
                                volume_uuid=DRIVE_ID_UUID)
    applog.hide_device(parse(DEVICE_XML.encode()), usb)
    assert applog.redact(f"{DRIVE_ID_SERIAL} {DRIVE_ID_UUID.lower()}") == "<serial> <volume>"


# --- which remembered device a drive not mounted is --------------------------------------------
#
# 1. its USB serial is the unit ID of a remembered device in hexadecimal; 2. the USB serial
# kept with one; 2b. the UUID of its volume kept with one; 3. the one remembered drive with its
# USB product, unless the serial or the UUID kept with it is another. No rule "the same model".

WIFE = 3003377320   # a Forerunner 55; b303e6a8 in hexadecimal
OTHER = 3003377337  # another Forerunner 55
VARIA_A, VARIA_B = 3000000101, 3000000102  # two Varias of one USB product
UUID_A, UUID_B, UUID_C = "1A2B-3C4D", "5E6F-7A8B", "9C0D-1E2F"


def _drive_tiles():
    """The tiles of the start page with the one drive found, not mounted."""
    from openexpress import devicelist, known_devices

    (found,) = gio_storage.find_ums_devices()
    return [(t.description, t.software_version, t.connected)
            for t in devicelist.tiles([gio_storage.probe(found)], known_devices.load(), None,
                                      False)]


def _entry_without_a_usb_product(unit):
    """devices.json as an older window wrote it: no USB product, no tile facts."""
    import json

    from openexpress import known_devices

    known_devices.path().parent.mkdir(parents=True, exist_ok=True)
    known_devices.path().write_text(json.dumps({"version": 1, "devices": {str(unit): {
        "description": "Forerunner 55", "part_number": "006-B3869-00",
        "software_version": "11.03", "kind": "ums", "first_seen": 1761400000.0,
        "last_seen": 1761400000.0}}}))
    assert known_devices.load()[unit].usb_product is None


@pytest.mark.parametrize("serial", [f"{WIFE:012x}", f"{WIFE:012X}"])
def test_an_entry_without_a_usb_product_is_known_by_the_usb_serial(drives, monkeypatch, serial):
    """The remembered Forerunner 55 and its drive not mounted are one tile, known by the USB
    serial, though its entry, written by an older window, has no USB product."""
    _entry_without_a_usb_product(WIFE)
    _unmounted(drives, monkeypatch, serial=serial)
    assert _drive_tiles() == [("Forerunner 55", "11.03", True)]


def test_a_device_remembered_over_mtp_is_known_by_its_usb_serial_as_a_drive(drives, monkeypatch):
    """A watch whose USB mode was switched to mass storage: the very same device."""
    from openexpress import devicelist, known_devices

    known_devices.remember(WIFE, "fēnix", "006-B0000-00", "1.00", "mtp")
    _unmounted(drives, monkeypatch, serial=f"{WIFE:012x}")
    (found,) = gio_storage.find_ums_devices()
    (tile,) = devicelist.tiles([gio_storage.probe(found)], known_devices.load(), None, False)
    assert (tile.description, tile.connected, tile.kind) == ("fēnix", True, "ums")


def test_the_kept_serial_tells_which_of_two_remembered_drives_it_is(drives, monkeypatch):
    from openexpress import known_devices

    for unit, version, serial in ((WIFE, "11.03", "7ZQ1W1FE0001"),
                                  (OTHER, "11.04", "7ZQ1W1FE0002")):
        known_devices.remember(unit, "Forerunner 55", "006-B3869-00", version, "ums",
                               usb_product=FR55, usb_serial=serial)
    _unmounted(drives, monkeypatch, serial="7zq1w1fe0002")  # any letter case
    assert _drive_tiles() == [("Forerunner 55", "11.04", True), ("Forerunner 55", "11.03", False)]


def test_the_kept_uuid_tells_a_drive_without_a_usb_serial(drives, monkeypatch):
    """A Varia Rearview Radar gives no USB serial; its volume has a UUID."""
    from openexpress import known_devices

    for unit, version, uuid in ((VARIA_A, "3.36", UUID_A), (VARIA_B, "3.37", UUID_B)):
        known_devices.remember(unit, "Varia RTL515", "006-B3592-03", version, "ums",
                               usb_product="20ee", volume_uuid=uuid)
    _unmounted(drives, monkeypatch, serial=None, uuid=UUID_B.lower(), product="20ee")
    assert _drive_tiles() == [("Varia RTL515", "3.37", True), ("Varia RTL515", "3.36", False)]


def test_two_varias_of_one_usb_product_with_other_uuids_are_two_tiles(drives, monkeypatch):
    """The one Varia remembered is not the one plugged in: its volume is another."""
    from openexpress import known_devices

    known_devices.remember(VARIA_A, "Varia RTL515", "006-B3592-03", "3.36", "ums",
                           usb_product="20ee", volume_uuid=UUID_A)
    _unmounted(drives, monkeypatch, serial=None, uuid=UUID_C, product="20ee")
    assert _drive_tiles() == [("", "", True), ("Varia RTL515", "3.36", False)]


def test_another_forerunner_55_is_not_taken_for_the_remembered_one(drives, monkeypatch):
    """The one remembered kept its USB serial: the one plugged in, with another, is another
    watch of the same model. Its tile says nothing of the remembered one."""
    from openexpress import devicelist, known_devices
    from openexpress.gui import start

    known_devices.remember(WIFE, "Forerunner 55", "006-B3869-00", "11.03", "ums",
                           usb_product=FR55, usb_serial="7ZQ1W1FE0001")
    _unmounted(drives, monkeypatch, serial="7ZQ1W1FE0002")
    assert _drive_tiles() == [("", "", True), ("Forerunner 55", "11.03", False)]
    (found,) = gio_storage.find_ums_devices()
    tile = devicelist.tiles([gio_storage.probe(found)], known_devices.load(), None, False)[0]
    assert [words for words, _s, _t in start.chips(tile)] == ["USB drive"]


@pytest.mark.parametrize(("serial", "uuid"), [(None, None), ("7ZQ1W1FE0009", UUID_C)])
def test_with_nothing_kept_to_say_otherwise_the_usb_product_tells_it(drives, monkeypatch,
                                                                     serial, uuid):
    """Rule 3: the one remembered drive with its USB product, which kept neither a serial nor
    a UUID (an entry written by an older window), whatever the drive gives."""
    from openexpress import known_devices

    known_devices.remember(WIFE, "Forerunner 55", "006-B3869-00", "11.03", "ums",
                           usb_product=FR55)
    _unmounted(drives, monkeypatch, serial=serial, uuid=uuid)
    assert _drive_tiles() == [("Forerunner 55", "11.03", True)]


def test_a_mounted_drive_that_cannot_be_read_is_never_said_to_be_not_mounted(drives, monkeypatch):
    from openexpress.device.storage import DeviceError, LocalStorage

    unix = usb_drive(drives, vendor="091e", product=FR55, serial=DRIVE_SERIAL)
    _monitor(monkeypatch, mounts=[FakeDriveMount(drive_folder(drives), unix)])
    assert len(gio_storage.find_ums_devices()) == 1

    def refused(self, path):
        raise DeviceError("made-up: input/output error")

    monkeypatch.setattr(LocalStorage, "exists", refused)
    assert gio_storage.find_ums_devices() == []
    assert gio_storage.drive_notice_text() == (
        "The Garmin device is connected as a USB drive, but openExpress cannot read "
        "GARMIN/GarminDevice.xml on it. Unplug the cable and plug it in again.")
