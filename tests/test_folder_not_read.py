"""A folder of the device that could not be listed is not an empty folder, nor one that is not
there. Over MTP a listing that fails is asked once more after a pause, once in the life of a
storage; a device that is gone from its place on USB is a device disconnected, said at once.
What looks a path up (resolve, exists, size, sizes, delete, listdir, walk_files) raises the
failure instead of answering "not there"; a folder that really is not there is simply not
there. A drive taken out is a device disconnected too. Over MTP the device, gvfs and the files
are made up (gio_fake.MtpFiles); a drive is a folder of the test, renamed when it is taken
out, or one the system fails to list (fakes.unread)."""

import pytest
from fakes import NOT_READ, in_language, unread
from gio_fake import GioOp, MtpFiles

from openexpress.device import storage

gio_storage = pytest.importorskip("openexpress.device.gio_storage")

URI = "mtp://Made_Up_Device/"
DISCONNECTED = ("The device was disconnected while openExpress was working with it. Plug it "
                "back in and try again.")
TREE = {"GARMIN/Activity/a.fit": 10, "GARMIN/Apps/b.prg": 20}


@pytest.fixture
def device(monkeypatch):
    """make(plan, there=True): the storage of a made-up device over MTP at a place on USB, and
    its files; `there`: whether the device is still at that place. `device.pauses`: the pauses
    before a listing was asked again."""
    made = []
    pauses = []

    def pause(seconds, usb):
        pauses.append(seconds)
        return ""

    monkeypatch.setattr(gio_storage, "_cut_short", pause)

    def make(plan=None, there=True):
        files = MtpFiles(TREE, plan=plan)
        made.append(files)
        st = gio_storage.GioStorage(URI + "Internal")
        st.root = files.file()
        st.usb = gio_storage.GarminUsb("51b4", 3, 14)
        monkeypatch.setattr(gio_storage, "usb_still_there", lambda usb: there)
        return st, files

    make.pauses = pauses
    yield make
    for files in made:
        files.clean()


def refused(*calls):
    return {("list", n): GioOp(says="error") for n in calls}


# --- over MTP ------------------------------------------------------------------------------------


def test_a_listing_refused_once_is_asked_again_and_gives_the_folder(device):
    st, files = device(refused(1))
    assert [e.name for e in st._list("GARMIN")] == ["Activity", "Apps"]
    assert files.calls.count("list") == 2
    assert device.pauses == [1.0]


def test_a_listing_that_answers_is_asked_once_and_waits_for_nothing(device):
    st, files = device()
    assert [e.name for e in st._list("GARMIN")] == ["Activity", "Apps"]
    assert files.calls.count("list") == 1 and device.pauses == []


NOT_READ_PL = ("openExpress nie mógł odczytać folderu GARMIN na urządzeniu, więc przerwał pracę "
               "w\u00a0tym miejscu. Poczekaj chwilę i\u00a0spróbuj ponownie.")
DISCONNECTED_PL = ("Urządzenie zostało odłączone w\u00a0trakcie pracy openExpress. Podłącz je "
                   "ponownie i\u00a0spróbuj jeszcze raz.")


@pytest.mark.parametrize(("language", "said"), [
    ("en", NOT_READ.format(folder="GARMIN")), ("pl", NOT_READ_PL)])
def test_a_listing_refused_twice_is_a_folder_that_could_not_be_read(device, language, said):
    st, files = device(refused(1, 2))
    with in_language(language), pytest.raises(storage.DeviceError) as error:
        st._list("GARMIN")
    assert str(error.value) == said
    assert files.calls.count("list") == 2


def test_the_top_level_that_could_not_be_read_is_named_as_a_listing_names_it(device):
    st, _files = device(refused(1, 2))
    with pytest.raises(storage.DeviceError) as error:
        st._list("")
    assert str(error.value) == NOT_READ.format(folder="/")


def test_only_one_listing_of_a_storage_is_asked_again(device):
    """The second folder that does not list fails at once: the pause is once for a storage."""
    st, files = device(refused(1, 2, 3))
    for folder in ("GARMIN/Activity", "GARMIN/Apps"):
        with pytest.raises(storage.DeviceError, match="could not read the folder"):
            st._list(folder)
    assert files.calls.count("list") == 3 and device.pauses == [1.0]


@pytest.mark.parametrize(("language", "said"), [("en", DISCONNECTED), ("pl", DISCONNECTED_PL)])
def test_a_listing_refused_by_a_device_gone_from_usb_is_a_device_disconnected(device, language,
                                                                             said):
    st, files = device(refused(1, 2), there=False)
    with in_language(language), pytest.raises(storage.DeviceError) as error:
        st._list("GARMIN")
    assert str(error.value) == said
    assert files.calls.count("list") == 1 and device.pauses == []  # not asked again


def test_a_device_that_leaves_usb_during_the_pause_is_a_device_disconnected(device, monkeypatch):
    st, files = device(refused(1, 2))
    monkeypatch.setattr(gio_storage, "_cut_short",
                        lambda seconds, usb: ": the device was unplugged")
    there = iter([True, False])
    monkeypatch.setattr(gio_storage, "usb_still_there", lambda usb: next(there))
    with pytest.raises(storage.DeviceError) as error:
        st._list("GARMIN")
    assert str(error.value) == DISCONNECTED
    assert files.calls.count("list") == 1


def test_a_folder_that_is_gone_is_not_asked_again_and_is_not_there(device):
    """What gvfs calls not found is a folder that is not there."""
    st, files = device({("list", 2): GioOp(says="not found")})
    assert st.resolve("GARMIN/Activity/a.fit") is None  # GARMIN listed, then Activity not found
    assert files.calls.count("list") == 2 and device.pauses == []


def test_a_folder_hidden_by_the_device_is_not_there(device):
    st, files = device()
    assert st.resolve("GARMIN/PROMPTS/en.vpm") is None
    assert not st.exists("GARMIN/PROMPTS")
    assert device.pauses == []


# --- what looks a path up --------------------------------------------------------------------------

FILE = "GARMIN/Activity/2026-10-01-10-00-00.fit"
LOOKS = {
    "resolve": lambda st: st.resolve(FILE),
    "exists": lambda st: st.exists(FILE),
    "size": lambda st: st.size(FILE),
    "sizes": lambda st: st.sizes([FILE]),
    "delete": lambda st: st.delete(FILE),
    "listdir": lambda st: st.listdir("GARMIN/Activity"),
    "listdir below": lambda st: st.listdir("GARMIN/Activity/below"),
    "walk_files": lambda st: st.walk_files("GARMIN/Activity"),
    "walk_files below": lambda st: st.walk_files("GARMIN/Activity/below"),
    "read": lambda st: st.read(FILE),
}


@pytest.mark.parametrize("look", sorted(LOOKS))
def test_a_folder_that_could_not_be_read_is_never_taken_for_empty_or_missing(device_root, look):
    st = unread(device_root, "GARMIN/Activity")
    with pytest.raises(storage.DeviceError) as error:
        LOOKS[look](st)
    assert str(error.value) == NOT_READ.format(folder="GARMIN/Activity")
    assert (device_root / FILE).exists()


@pytest.mark.parametrize("look", ["resolve", "exists", "size", "sizes", "delete"])
def test_a_folder_on_the_way_that_could_not_be_read_fails_the_look_too(device_root, look):
    st = unread(device_root, "GARMIN")
    with pytest.raises(storage.DeviceError) as error:
        LOOKS[look](st)
    assert str(error.value) == NOT_READ.format(folder="GARMIN")


def test_a_folder_that_is_not_there_is_not_there(device_root):
    st = unread(device_root, "GARMIN/Activity")
    assert st.resolve("GARMIN/NoSuch/x.fit") is None
    assert not st.exists("GARMIN/NoSuch")
    assert st.size("GARMIN/Monitor/none.fit") is None
    assert st.sizes(["GARMIN/NoSuch/x", "GARMIN/Monitor/M1.FIT"])["GARMIN/NoSuch/x"] is None
    assert st.delete("GARMIN/NoSuch/x.fit") is False
    assert st.listdir("GARMIN/NoSuch") == [] and st.walk_files("GARMIN/NoSuch") == []
    assert st.resolve("GARMIN/GarminDevice.xml/x") is None  # a file on the way


def test_the_other_folders_are_read(device_root):
    st = unread(device_root, "GARMIN/Activity")
    assert st.exists("GARMIN/Monitor/M1.FIT")
    assert [e.name for e in st.listdir("GARMIN/Settings")] == ["Settings.fit"]


def test_a_write_into_a_folder_that_could_not_be_read_writes_nothing(device_root):
    st = unread(device_root, "GARMIN/Activity")
    with pytest.raises(storage.DeviceError) as error:
        st.write("GARMIN/Activity/new.fit", b"made-up")
    assert str(error.value) == NOT_READ.format(folder="GARMIN/Activity")
    assert not (device_root / "GARMIN/Activity/new.fit").exists()


def test_a_file_written_whose_folder_then_cannot_be_read_stays_and_is_not_called_deleted(
        device_root, caplog):
    """The check of a write lists the folder: a failure of that listing says nothing of the
    file, which is left as it was written."""
    st = unread(device_root, "GARMIN/NewFiles", after=1)  # the listing of the write goes well
    with caplog.at_level("WARNING", logger="openexpress"), \
            pytest.raises(storage.DeviceError) as error:
        st.write_checked("GARMIN/NewFiles/new.fit", b"made-up")
    assert str(error.value) == NOT_READ.format(folder="GARMIN/NewFiles")
    assert (device_root / "GARMIN/NewFiles/new.fit").read_bytes() == b"made-up"
    assert "deleted" not in caplog.text


# --- what goes on beside a folder that could not be read -------------------------------------------


def test_the_journal_after_a_background_sync_ends_quietly_when_the_device_is_gone(monkeypatch,
                                                                                 caplog):
    """The sync is done and said: a device unplugged while its journal is read is one line of
    the log, never an error of the service's thread."""
    import types

    from openexpress import activity_journal, watch

    def gone(*_args, **_more):
        raise storage.DeviceDisconnected

    monkeypatch.setattr(activity_journal, "at_connection", gone)
    with caplog.at_level("INFO", logger="openexpress"):
        watch.Watcher._journal(types.SimpleNamespace(device=None, storage=None))
    assert "activity journal: the device is gone" in caplog.text


def test_a_child_that_goes_while_its_folder_is_listed_is_left_out(device_root, monkeypatch):
    """A file removed between the listing of the names and the look at each: the folder is
    read, without it."""
    from pathlib import Path

    plain = Path.lstat
    vanished = device_root / "GARMIN/Monitor/M1.FIT"

    def lstat(self):
        if self == vanished:
            raise FileNotFoundError(2, "No such file or directory")
        return plain(self)

    monkeypatch.setattr(Path, "stat", lambda self, **_k: lstat(self))
    monkeypatch.setattr(Path, "lstat", lstat)
    st = storage.LocalStorage(device_root)
    assert st.listdir("GARMIN/Monitor") == []


def test_a_storage_whose_folder_could_not_be_read_is_not_a_device_without_its_file(monkeypatch):
    """Opening: the device lists its one storage, whose top level then does not list. That is
    said, not taken for a device without GarminDevice.xml."""
    real, made = gio_storage.GioStorage, []
    trees = [({"Internal/placeholder": 1}, None),  # the device: its storage
             ({"GARMIN/GarminDevice.xml": b"<Device/>"}, refused(1, 2))]

    def storage_of(uri):
        tree, plan = trees[len(made)]
        made.append(MtpFiles(tree, plan=plan))
        st = real(uri)
        st.root = made[-1].file()
        return st

    monkeypatch.setattr(gio_storage, "_cut_short", lambda seconds, usb: "")
    monkeypatch.setattr(gio_storage, "_still_stalled", lambda usb: False)
    monkeypatch.setattr(gio_storage, "_note_mounted", lambda *args, **more: None)
    monkeypatch.setattr(gio_storage, "GioStorage", storage_of)
    try:
        with pytest.raises(storage.DeviceError) as error:
            gio_storage._mtp_storage(URI, None)
    finally:
        for files in made:
            files.clean()
    assert str(error.value) == NOT_READ.format(folder="/")
    assert not isinstance(error.value, gio_storage.NotThereYet)



def test_the_command_lines_look_at_the_errors_goes_on_without_the_event_logs(device_root, caplog):
    """`diagnostics` and `report` read what they can: whether the device has event logs to
    copy is not known when a folder on the way to them could not be read."""
    import types

    from openexpress import diagnostics

    st = unread(device_root, "GARMIN")
    st.device_uri = "mtp://Made_Up_Device/"  # as a device over MTP, which may hide them
    with caplog.at_level("INFO", logger="openexpress"):
        read = diagnostics.read_now(types.SimpleNamespace(unit_id=1234), st)
    assert read.hidden_logs is False
    assert "diagnostics: the event logs not looked for (FolderNotRead)" in caplog.text


# --- a drive taken out -------------------------------------------------------------------------------


def _drive(root):
    return storage.UmsStorage(root, "file:///made-up/GARMIN/")


@pytest.mark.parametrize("look", sorted(LOOKS))
def test_a_drive_taken_out_is_a_device_disconnected_not_an_empty_one(device_root, tmp_path, look):
    """Unplugged or unmounted, the folder the system mounted the drive at is gone: nothing of
    it is "not there", the device is."""
    drive = _drive(device_root)
    assert drive.exists(FILE)
    device_root.rename(tmp_path / "taken out")
    with pytest.raises(storage.DeviceDisconnected) as error:
        LOOKS[look](drive)
    assert str(error.value) == DISCONNECTED


def test_a_question_about_one_file_of_a_drive_taken_out_is_a_device_disconnected(device_root,
                                                                                tmp_path):
    drive = _drive(device_root)
    assert drive.info(FILE).size > 0
    device_root.rename(tmp_path / "taken out")
    with pytest.raises(storage.DeviceDisconnected):
        drive.info(FILE)


def test_a_write_to_a_drive_taken_out_is_a_device_disconnected(device_root, tmp_path):
    drive = _drive(device_root)
    device_root.rename(tmp_path / "taken out")
    with pytest.raises(storage.DeviceDisconnected):
        drive.write("GARMIN/NewFiles/new.fit", b"made-up")


def test_a_drive_taken_out_while_a_folder_is_listed_is_a_device_disconnected(device_root, tmp_path,
                                                                              monkeypatch):
    """The names of the folder were read, the files are gone before each is looked at: the
    listing would come back short, as of a folder with fewer files."""
    from pathlib import Path

    drive = _drive(device_root)
    plain = Path.stat

    def stat(self, **more):
        if device_root.exists() and self.parent == device_root / "GARMIN/Activity":
            device_root.rename(tmp_path / "taken out")
        return plain(self, **more)

    monkeypatch.setattr(Path, "stat", stat)
    with pytest.raises(storage.DeviceDisconnected):
        drive.list_at("GARMIN/Activity")


def test_a_listing_the_system_fails_on_a_drive_just_taken_out_is_a_device_disconnected(
        device_root, tmp_path):
    """Unplugged, before the system unmounts it: the listing fails with an error of the system,
    and the folder the drive was mounted at is gone by the time it is looked for."""
    gone = []
    drive = unread(_drive(device_root), "GARMIN/Activity",
                   when=lambda: gone or gone.append(device_root.rename(tmp_path / "out")) or True)
    with pytest.raises(storage.DeviceDisconnected):
        drive.list_at("GARMIN/Activity")


@pytest.mark.parametrize("asked", ["free_space", "capacity"])
def test_the_space_of_a_drive_taken_out_is_a_device_disconnected(device_root, tmp_path, asked):
    drive = _drive(device_root)
    assert getattr(drive, asked)() > 0
    device_root.rename(tmp_path / "taken out")
    with pytest.raises(storage.DeviceDisconnected):
        getattr(drive, asked)()


def test_on_a_drive_that_is_there_what_is_not_there_is_not_there(device_root):
    drive = _drive(device_root)
    assert drive.resolve("GARMIN/NoSuch/x.fit") is None and not drive.exists("GARMIN/NoSuch")
    assert drive.info("GARMIN/Activity/none.fit") is None
    assert drive.listdir("GARMIN/NoSuch") == []
    assert drive.delete("GARMIN/NoSuch/x.fit") is False


def test_a_folder_given_with_path_that_is_gone_is_a_folder_that_is_not_there(device_root,
                                                                            tmp_path):
    """Only a drive is a device that can be taken out: a folder of this computer is read as
    it is."""
    st = storage.LocalStorage(device_root)
    device_root.rename(tmp_path / "moved")
    assert st.resolve(FILE) is None and not st.exists("GARMIN")
