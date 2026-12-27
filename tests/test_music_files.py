"""Music: where copied tracks go, and which files a removal pattern matches."""

import shutil
from pathlib import Path

import pytest
from test_ciq_music import iq_device  # noqa: F401 - iq_device: a fixture

from openexpress import cli, music
from openexpress.cli import main

# --- music ----------------------------------------------------------------------------


def _track(local, album, disc=None, size=10):
    return music.Track(local=Path(local), artist="Art", album=album, compilation=False,
                       kind="track", size=size, disc=disc)


def test_plan_copy_disambiguates_duplicates(iq_device):
    st, dev = iq_device
    tracks = [_track("/a/CD1/01 Intro.mp3", "Alb", 1), _track("/a/CD2/01 Intro.mp3", "Alb", 2),
              _track("/b/01 intro.MP3", "alb"), _track("/c/01 Intro.mp3", "Alb")]
    dests = [d for _t, d in music.plan_copy(tracks, dev, st).to_copy]
    assert dests == ["Music/Art/Alb/01 Intro.mp3", "Music/Art/Alb/2-01 Intro.mp3",
                     "Music/Art/alb/01 intro (2).MP3", "Music/Art/Alb/01 Intro (3).mp3"]
    assert len({d.casefold() for d in dests}) == 4


def test_scan_direct_file_does_not_use_parent_folders(iq_device, tmp_path):
    st, dev = iq_device
    home = tmp_path / "home" / "user"
    home.mkdir(parents=True)
    f = home / "song.mp3"
    f.write_bytes(b"\x00" * 10)
    t = music.scan([f], dev)[0]
    assert t.artist == "" and t.album == ""
    assert t.device_path(dev) == "Music/Unknown/Unknown/song.mp3"
    lib = tmp_path / "lib"
    (lib / "Album").mkdir(parents=True)
    shutil.copy(f, lib / "Album" / "x.mp3")
    shutil.copy(f, lib / "top.mp3")
    by_name = {t.local.name: t for t in music.scan([lib], dev)}
    assert (by_name["x.mp3"].artist, by_name["x.mp3"].album) == ("", "Album")
    assert (by_name["top.mp3"].artist, by_name["top.mp3"].album) == ("", "")


# --- music remove matching ---------------------------------------------------------------

PATHS = ["Music/Pink Floyd/The Wall/01 In the Flesh.mp3",
         "Music/Various Artists/Hits/02 Song.mp3",
         "Podcasts/Daily News/ep1.mp3",
         "Music/Road trip.m3u8"]


ROOTS = ["Music/", "Podcasts"]


def test_music_match_rules():
    m = cli.match_music_paths
    assert m(PATHS, ROOTS, ["floyd"]) == [PATHS[0]]
    assert m(PATHS, ROOTS, ["flesh"]) == [PATHS[0]]
    assert m(PATHS, ROOTS, ["daily news"]) == [PATHS[2]]
    assert m(PATHS, ROOTS, ["ROAD TRIP"]) == [PATHS[3]]
    assert m(PATHS, ROOTS, ["/music/various artists/hits/02 song.mp3"]) == [PATHS[1]]
    # The top media folder never matches.
    assert m(PATHS, ROOTS, ["music"]) == []
    assert m(PATHS, ROOTS, ["podcasts"]) == []
    assert m(PATHS, ROOTS, ["   "]) == []


@pytest.mark.parametrize("pattern", ["", "  ", "ab"])
def test_music_remove_rejects_short_patterns(device_root, xdg, capsys, pattern):
    assert main(["--path", str(device_root), "music", "remove", pattern, "--apply"]) == 1
    assert "at least 3 characters" in capsys.readouterr().err


def test_a_short_pattern_is_refused_before_the_device_is_opened(monkeypatch, xdg, capsys):
    """A mistake of the command line: said at once, without waiting for the device."""
    monkeypatch.setattr(cli, "open_device", lambda args: pytest.fail("the device was opened"))
    assert main(["music", "remove", "ab", "--apply"]) == 1
    assert "at least 3 characters" in capsys.readouterr().err


# --- the folders a removal leaves empty --------------------------------------------------------
#
# On a USB drive and over MTP the folders of the files removed (an album, an artist) that the
# removal left empty go too, never a folder of a kind, never one empty before, never one with
# anything in it.

TREE = {"Music/Artist A/Album B/01 Song.mp3": b"a", "Music/Artist A/Album B/02 Song.mp3": b"b",
        "Music/Artist A/Album C/03 Song.mp3": b"c", "Music/Artist A/Mixed/04 Song.mp3": b"d",
        "Music/Artist A/Mixed/cover.jpg": b"not music", "Music/Solo/Only/05 Song.mp3": b"e",
        "Music/06 Song.mp3": b"f", "Podcasts/Show/ep1.mp3": b"g"}


def _drive(root: Path, files=TREE, empty=("Music/Empty before",)):
    from openexpress.device.storage import UmsStorage

    for name, data in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    for name in empty:
        (root / name).mkdir(parents=True, exist_ok=True)
    return UmsStorage(root, "file:///made-up/GARMIN/")


def _folders(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*") if p.is_dir()}


def test_on_a_usb_drive_only_the_folders_this_removal_left_empty_go(iq_device):
    storage, dev = iq_device
    root = storage.root
    drive = _drive(root)
    roots = music.kind_roots(dev)
    removed = music.remove(drive, ["Music/Artist A/Album B/01 Song.mp3",
                                   "Music/Artist A/Album B/02 Song.mp3",
                                   "Music/Artist A/Mixed/04 Song.mp3"], roots)
    assert list(removed) == ["Music/Artist A/Album B/01 Song.mp3",
                             "Music/Artist A/Album B/02 Song.mp3",
                             "Music/Artist A/Mixed/04 Song.mp3"]
    assert removed.folders == ["Music/Artist A/Album B"]
    # One file not music left in it; an artist with albums left; one empty before; the kind's.
    assert {"Music/Artist A/Mixed", "Music/Artist A", "Music/Empty before", "Music"} <= _folders(root)
    removed = music.remove(drive, ["Music/Solo/Only/05 Song.mp3", "Podcasts/Show/ep1.mp3",
                                   "Music/06 Song.mp3"], roots)
    assert removed.folders == ["Music/Solo/Only", "Music/Solo", "Podcasts/Show"]
    assert {"Music", "Podcasts", "Music/Empty before"} <= _folders(root)
    assert not {"Music/Solo", "Music/Solo/Only", "Podcasts/Show"} & _folders(root)


MTP_FOLDERS = {"Music": None, "Music/Artist A": None, "Music/Artist A/Album B": None,
               "Music/Artist A/Mixed": None, "Music/Empty before": None, "Music/Solo": None,
               "Music/Solo/Only": None}
MTP_FILES = {"Music/Artist A/Album B/01 Song.mp3": b"a", "Music/Artist A/Album B/02 Song.mp3": b"b",
             "Music/Artist A/Mixed/04 Song.mp3": b"d", "Music/Artist A/Mixed/cover.jpg": b"not music",
             "Music/Solo/Only/05 Song.mp3": b"e"}


def _over_mtp():
    """A device over MTP (GioStorage) on made-up gvfs files: TREE's music, folders listed."""
    from gio_fake import MtpFiles

    from openexpress.device.gio_storage import GioStorage

    files = MtpFiles(MTP_FOLDERS | MTP_FILES)
    mtp = GioStorage("mtp://Made_Up_Device/Internal")
    mtp.root = files.file()
    assert not mtp.mass_storage
    return mtp, files


def test_over_mtp_only_the_folders_this_removal_left_empty_go(iq_device):
    """As on a USB drive: the album and the artist the removal emptied go, the deepest first;
    a folder with anything left in it, one empty before and the folder of the kind stay."""
    _storage, dev = iq_device
    mtp, files = _over_mtp()
    try:
        removed = music.remove(mtp, ["Music/Artist A/Album B/01 Song.mp3",
                                     "Music/Artist A/Album B/02 Song.mp3",
                                     "Music/Artist A/Mixed/04 Song.mp3",
                                     "Music/Solo/Only/05 Song.mp3"], music.kind_roots(dev))
    finally:
        files.clean()
    assert removed.folders == ["Music/Artist A/Album B", "Music/Solo/Only", "Music/Solo"]
    assert files.tree == {"Music": None, "Music/Artist A": None, "Music/Artist A/Mixed": None,
                          "Music/Empty before": None,
                          "Music/Artist A/Mixed/cover.jpg": b"not music"}


def test_over_mtp_a_folder_the_device_will_not_remove_stays(iq_device, monkeypatch, caplog):
    """A folder gvfs refuses (something in it the listing did not show): it stays, the music
    is removed all the same, one line in the log."""
    import logging

    from gi.repository import Gio, GLib

    from openexpress.device.gio_storage import GioStorage

    _storage, dev = iq_device
    mtp, files = _over_mtp()

    def refused(self, cancellable=None):
        if self.files.is_folder(self.path):
            raise GLib.Error.new_literal(Gio.io_error_quark(), "made-up refusal: not empty",
                                         Gio.IOErrorEnum.NOT_EMPTY)
        del self.files.tree[self.path]

    monkeypatch.setattr(type(mtp.root), "delete", refused)
    try:
        with caplog.at_level(logging.INFO, logger="openexpress.music"):
            removed = music.remove(mtp, ["Music/Solo/Only/05 Song.mp3"], music.kind_roots(dev))
    finally:
        files.clean()
    assert isinstance(mtp, GioStorage)
    assert list(removed) == ["Music/Solo/Only/05 Song.mp3"] and removed.folders == []
    assert {"Music/Solo", "Music/Solo/Only"} <= set(files.tree)
    assert "music: an empty folder left on the device (DeviceError)" in [
        r.getMessage() for r in caplog.records]


def test_over_mtp_no_hidden_folder_is_removed(iq_device):
    """A folder whose path has a name beginning with a dot stays over MTP too, emptied or not."""
    from gio_fake import MtpFiles

    from openexpress.device.gio_storage import GioStorage

    files = MtpFiles({"Music": None, "Music/.cache": None, "Music/.cache/Album": None,
                      "Music/.cache/Album/01 Song.mp3": b"a"})
    mtp = GioStorage("mtp://Made_Up_Device/Internal")
    mtp.root = files.file()
    try:
        removed = music.remove(mtp, ["Music/.cache/Album/01 Song.mp3"], ["Music"])
    finally:
        files.clean()
    assert len(removed) == 1 and removed.folders == []
    assert {"Music/.cache", "Music/.cache/Album"} <= set(files.tree)


def test_over_mtp_the_removal_of_a_folder_lists_it_first_and_is_never_recursive(iq_device):
    """A folder with anything in it is refused before gvfs is asked to delete it; the root is
    refused; an empty folder goes, once."""
    from openexpress.device.storage import DeviceError

    mtp, files = _over_mtp()
    try:
        with pytest.raises(DeviceError):
            mtp.remove_empty_folder("Music/Artist A/Mixed")
        with pytest.raises(DeviceError):
            mtp.remove_empty_folder("")
        assert files.calls.count("delete") == 0
        assert mtp.remove_empty_folder("Music/Empty before") is True
        assert mtp.remove_empty_folder("Music/Empty before") is False  # not there any more
    finally:
        files.clean()
    assert files.calls.count("delete") == 1
    assert "Music/Artist A/Mixed/cover.jpg" in files.tree and "Music/Empty before" not in files.tree


def test_on_a_usb_drive_no_hidden_folder_is_removed(iq_device, caplog):
    """A folder whose path has a name beginning with a dot (below the folder of a kind, or the
    folder of a kind itself, like .System of a car navigator) stays, emptied or not."""
    import logging

    storage, _dev = iq_device
    drive = _drive(storage.root, {"Music/.cache/Album/01 Song.mp3": b"a",
                                  ".System/Music/Album/02 Song.mp3": b"b"}, empty=())
    with caplog.at_level(logging.INFO, logger="openexpress.music"):
        removed = music.remove(drive, ["Music/.cache/Album/01 Song.mp3",
                                       ".System/Music/Album/02 Song.mp3"],
                               ["Music", ".System/Music"])
    assert len(removed) == 2 and removed.folders == []
    assert {"Music/.cache/Album", "Music/.cache", ".System/Music/Album"} <= _folders(storage.root)
    assert "music: 3 folders left as they are: in a hidden folder" in [
        r.getMessage() for r in caplog.records]


def test_a_device_not_responding_at_a_folder_is_not_a_failure_of_the_removal(iq_device,
                                                                              monkeypatch):
    from openexpress.device.storage import DeviceNotResponding, UmsStorage

    def gone(self, path):
        raise DeviceNotResponding("made-up: no answer")

    storage, dev = iq_device
    drive = _drive(storage.root)
    monkeypatch.setattr(UmsStorage, "listdir", gone)
    removed = music.remove(drive, ["Music/Solo/Only/05 Song.mp3"], music.kind_roots(dev))
    assert list(removed) == ["Music/Solo/Only/05 Song.mp3"] and removed.folders == []
    assert "Music/Solo/Only" in _folders(storage.root)


def test_the_removal_of_a_folder_refuses_one_with_anything_in_it_and_the_root(iq_device):
    from openexpress.device.storage import DeviceError

    storage, _dev = iq_device
    drive = _drive(storage.root)
    with pytest.raises(DeviceError):
        drive.remove_empty_folder("Music/Artist A/Mixed")
    with pytest.raises(DeviceError):
        drive.remove_empty_folder("")
    assert "Music/Artist A/Mixed" in _folders(storage.root)
    assert drive.remove_empty_folder("Music/Empty before") is True
    assert drive.remove_empty_folder("Music/Empty before") is False  # not there any more


def test_a_folder_that_cannot_be_removed_stays_and_the_music_is_removed(iq_device, monkeypatch,
                                                                         caplog):
    import logging

    from openexpress.device.storage import DeviceError, UmsStorage

    def refused(self, real_path):
        raise DeviceError("made-up: the drive refused it")

    storage, dev = iq_device
    drive = _drive(storage.root)
    monkeypatch.setattr(UmsStorage, "_rmdir", refused)
    with caplog.at_level(logging.INFO, logger="openexpress.music"):
        removed = music.remove(drive, ["Music/Artist A/Album C/03 Song.mp3"],
                               music.kind_roots(dev))
    assert list(removed) == ["Music/Artist A/Album C/03 Song.mp3"] and removed.folders == []
    assert not (storage.root / "Music/Artist A/Album C/03 Song.mp3").exists()
    assert "music: an empty folder left on the device (DeviceError)" in [
        r.getMessage() for r in caplog.records]


@pytest.mark.parametrize(("language", "said"), [
    ("en", ["Removed 2 files.", "Removed 1 empty folder."]),
    ("pl", ["Usunięto 2 pliki.", "Usunięto 1 pusty folder."])])
def test_the_command_line_says_the_empty_folders_it_removed_on_a_usb_drive(
        iq_device, monkeypatch, xdg, capsys, language, said):
    from fakes import in_language

    storage, dev = iq_device
    drive = _drive(storage.root)
    monkeypatch.setattr(cli, "open_device", lambda args: (drive, dev))
    with in_language(language):
        assert main(["music", "remove", "Album B", "--apply"]) == 0
    assert capsys.readouterr().out.splitlines()[-2:] == said
    assert "Music/Artist A/Album B" not in _folders(storage.root)


@pytest.mark.parametrize(("language", "said"), [
    ("en", ["Removed 2 files.", "Removed 1 empty folder."]),
    ("pl", ["Usunięto 2 pliki.", "Usunięto 1 pusty folder."])])
def test_the_command_line_removes_the_folders_left_empty_over_mtp(
        iq_device, monkeypatch, xdg, capsys, language, said):
    from fakes import in_language

    _storage, dev = iq_device
    mtp, files = _over_mtp()
    monkeypatch.setattr(cli, "open_device", lambda args: (mtp, dev))
    try:
        with in_language(language):
            assert main(["music", "remove", "Album B", "--apply"]) == 0
    finally:
        files.clean()
    assert capsys.readouterr().out.splitlines()[-2:] == said
    assert "Music/Artist A/Album B" not in files.tree and "Music/Artist A" in files.tree


# --- a folder of the music that could not be read ------------------------------------------------


def test_a_removal_from_a_folder_that_could_not_be_read_removes_nothing_and_says_so(tmp_path):
    from fakes import NOT_READ, unread

    from openexpress.device.storage import DeviceError

    drive = unread(_drive(tmp_path), "Music/Artist A")
    with pytest.raises(DeviceError) as error:
        music.remove(drive, ["Music/Artist A/Album B/01 Song.mp3"], ["Music"])
    assert str(error.value) == NOT_READ.format(folder="Music/Artist A")
    assert (tmp_path / "Music/Artist A/Album B/01 Song.mp3").exists()


def test_the_command_line_says_a_drive_taken_out_and_ends_with_1(iq_device, monkeypatch, xdg,
                                                                capsys, tmp_path):
    """Taken out before the command lists it: said, not "nothing to remove"."""
    storage, dev = iq_device
    drive = _drive(storage.root)
    monkeypatch.setattr(cli, "open_device", lambda args: (drive, dev))
    storage.root.rename(tmp_path / "taken out")
    assert main(["music", "remove", "Album B", "--apply"]) == 1
    assert capsys.readouterr().err.splitlines()[-1] == (
        "Error: The device was disconnected while openExpress was working with it. Plug it back "
        "in and try again.")


# --- what is left out is said ----------------------------------------------------------------------


@pytest.fixture
def add(iq_device, monkeypatch, xdg, capsys):
    """add(*options): `openexpress music add` on the made-up watch (MP3 music and podcasts); its
    exit code, the lines it said and its error."""
    storage, dev = iq_device
    monkeypatch.setattr(cli, "open_device", lambda args: (storage, dev))

    def run(*options):
        code = main(["music", "add", *map(str, options)])
        said = capsys.readouterr()
        return code, said.out.splitlines(), said.err.splitlines()

    run.root, run.device = storage.root, dev
    return run


def _library(root: Path, *names) -> Path:
    for name in names:
        (root / "lib" / name).parent.mkdir(parents=True, exist_ok=True)
        (root / "lib" / name).write_bytes(b"made-up audio")
    return root / "lib"


NO_FORMAT = "format not supported by the device"


def test_music_add_names_the_audio_files_it_leaves_out(add, tmp_path):
    """Audio of a format the device does not declare; a cover or a text of the folder is none."""
    lib = _library(tmp_path, "a/1.mp3", "a/2.flac", "a/3.ogg", "a/cover.jpg", "a/notes.txt")
    code, said, _err = add(lib, "--apply")
    assert code == 0 and said[-1] == "Done."
    at = said.index("2 tracks cannot be added:")
    assert said[at + 1:at + 3] == [f"• 2.flac ({NO_FORMAT})", f"• 3.ogg ({NO_FORMAT})"]
    assert not any("cover" in line or "notes" in line for line in said)


def test_music_add_with_nothing_the_device_plays_ends_with_1_and_no_playlist(add, tmp_path):
    lib = _library(tmp_path, "1.flac")
    before = sorted(add.root.rglob("*"))
    code, said, _err = add(lib, "--playlist", "Run", "--apply")
    assert code == 1 and f"• 1.flac ({NO_FORMAT})" in said and "Done." not in said
    assert sorted(add.root.rglob("*")) == before


def test_music_add_says_the_playlist_it_replaces(add, tmp_path):
    lib = _library(tmp_path, "1.mp3")
    (add.root / "Music").mkdir(exist_ok=True)
    (add.root / "Music/Run.m3u8").write_text("Music/old.mp3\n")
    code, said, _err = add(lib, "--playlist", "Run")
    assert code == 0
    assert "A playlist with this name is already on the device and will be replaced." in said


def test_music_add_with_a_playlist_a_device_does_not_take_copies_nothing(add, tmp_path,
                                                                         monkeypatch):
    lib = _library(tmp_path, "1.mp3")
    monkeypatch.setattr(add.device, "files", [f for f in add.device.files
                                              if f.datatype != "MEDIA_PLAYLIST"])
    code, _said, err = add(lib, "--playlist", "Run", "--apply")
    assert code == 1 and err[-1] == "Error: This device does not support playlists"
    assert not list((add.root / "Music").rglob("*.mp3"))


def test_a_podcast_goes_with_the_music_on_a_device_without_podcasts(add, tmp_path, monkeypatch):
    lib = _library(tmp_path, "1.mp3")
    monkeypatch.setattr(music, "read_tags", lambda path: {"genre": "Podcast"})
    assert music.scan([lib], add.device)[0].kind == "podcast"
    monkeypatch.setattr(add.device, "files", [f for f in add.device.files
                                              if f.datatype != "MEDIA_PODCAST"])
    assert [t.kind for t in music.scan([lib], add.device)] == ["track"]


def test_a_linked_folder_is_read_and_one_that_cannot_be_is_said(add, tmp_path):
    lib = _library(tmp_path, "1.mp3", "locked/2.mp3")
    _library(tmp_path / "other disk", "3.mp3")
    (lib / "linked").symlink_to(tmp_path / "other disk/lib")
    (lib / "linked/round").symlink_to(lib)  # a link back is no endless walk
    (lib / "locked").chmod(0)
    try:
        code, said, _err = add(lib)
    finally:
        (lib / "locked").chmod(0o700)
    assert code == 0 and said[0].startswith("Found 2 playable files")
    assert [line for line in said if line.startswith("• locked (")]


def test_music_remove_with_a_text_that_matches_nothing_removes_nothing(iq_device, monkeypatch,
                                                                       xdg, capsys):
    storage, dev = iq_device
    drive = _drive(storage.root)
    monkeypatch.setattr(cli, "open_device", lambda args: (drive, dev))
    assert main(["music", "remove", "Album B", "Albun C", "--apply"]) == 1
    assert capsys.readouterr().err.splitlines()[-1] == (
        "Error: Nothing on the device matches “Albun C”; nothing was removed.")
    assert (storage.root / "Music/Artist A/Album B/01 Song.mp3").exists()


def test_a_playlist_of_windows_begins_with_its_first_track(tmp_path):
    """A mark of UTF-8 before the first line is no part of it."""
    lib = _library(tmp_path, "1.mp3")
    (lib / "w.m3u8").write_bytes(b"\xef\xbb\xbf" + b"1.mp3\r\n")
    assert music.read_m3u(lib / "w.m3u8") == [lib / "1.mp3"]


@pytest.mark.parametrize(("by_name", "code"), [(True, 1), (False, 0)], ids=["named", "in-folder"])
def test_a_file_asked_for_by_name_and_left_out_is_an_error_one_of_a_folder_is_not(
        iq_device, device_root, tmp_path, by_name, code):
    from openexpress.cli import main

    folder = tmp_path / "songs"
    folder.mkdir()
    for name in ("a.mp3", "b.flac"):
        (folder / name).write_bytes(b"made up")
    asked = sorted(folder.iterdir()) if by_name else [folder]
    assert main(["--path", str(device_root), "music", "add", *map(str, asked), "--apply"]) == code


# --- a file the device does not let go -----------------------------------------------------------

KEPT = "Music/Artist A/Album B/02 Song.mp3"
KEPT_LINES = ["1 file could not be removed:",
              f"• Cannot delete {KEPT}: libmtp: could not delete object.",
              "The device may still be using it; restart the device and try again."]


@pytest.fixture
def keeps_one(iq_device, monkeypatch, request):
    """A drive that does not let go of the files named (KEPT): (drive, device)."""
    from openexpress.device.storage import DeviceError

    storage, dev = iq_device
    drive = _drive(storage.root)
    kept, delete = getattr(request, "param", [KEPT]), drive._delete

    def refuses(path):
        if path in kept:
            raise DeviceError(f"Cannot delete {path}: libmtp: could not delete object.")
        delete(path)

    monkeypatch.setattr(drive, "_delete", refuses)
    monkeypatch.setattr(cli, "open_device", lambda args: (drive, dev))
    return drive, dev


def test_a_file_the_device_keeps_does_not_stop_the_removal_of_the_others(keeps_one, xdg, capsys):
    drive, _dev = keeps_one
    assert main(["music", "remove", "Album B", "Album C", "--apply"]) == 1
    said = capsys.readouterr().out.splitlines()
    assert said[-5:] == ["Removed 2 files.", "Removed 1 empty folder.", *KEPT_LINES]
    assert [p.name for p in drive.root.glob("Music/Artist A/Album [BC]/*")] == ["02 Song.mp3"]


@pytest.mark.parametrize("keeps_one", [[KEPT, "Music/Artist A/Album B/01 Song.mp3"]],
                         indirect=True)
def test_two_files_the_device_keeps_are_both_named(keeps_one, xdg, capsys):
    assert main(["music", "remove", "Album B", "--apply"]) == 1
    said = capsys.readouterr().out.splitlines()
    assert said[-5] == "Removed 0 files." and said[-4] == "2 files could not be removed:"
    assert said[-1] == "The device may still be using them; restart the device and try again."


def test_a_device_lost_during_a_removal_still_stops_it(keeps_one, monkeypatch):
    from openexpress.device.storage import DeviceLost

    drive, _dev = keeps_one

    def lost(path):
        raise DeviceLost("gone")

    monkeypatch.setattr(drive, "_delete", lost)
    with pytest.raises(DeviceLost):
        music.remove(drive, [KEPT, "Music/Artist A/Album C/03 Song.mp3"], ["Music"])


@pytest.mark.needs_display
@pytest.mark.parametrize("paths, heading, first", [
    ([KEPT, "Music/Artist A/Album C/03 Song.mp3"], "Not All Music Removed",
     ["Removed 1 file.", ""]),
    ([KEPT], "Music Not Removed", [])])
def test_the_window_names_the_file_the_device_keeps(keeps_one, paths, heading, first):
    from fakes import RunNow, device_session, window, window_methods

    drive, dev = keeps_one
    told, toasts, read_again = [], [], []
    win = window(session=device_session(storage=drive, device=dev), run_task=RunNow(),
                 load_section=lambda key, force=False: read_again.append(key),
                 toast=toasts.append,
                 error=lambda title, text, private=False: told.append((title, text, private)))
    window_methods(win, ["remove_music", "_removed_files"])
    win.remove_music(paths)
    assert told == [(heading, "\n".join([*first, *KEPT_LINES]), True)]
    assert toasts == [] and read_again == ["music"]


def test_podcasts_for_a_device_without_them_are_refused_not_copied_as_music(iq_device, tmp_path):
    _storage, dev = iq_device
    dev.files = [f for f in dev.files if f.datatype != "MEDIA_PODCAST"]
    (tmp_path / "talk.mp3").write_bytes(b"x")
    with pytest.raises(music.MusicError, match="This device does not accept podcasts"):
        music.scan([tmp_path / "talk.mp3"], dev, forced_kind="podcast")


def test_a_device_unplugged_during_the_last_deletion_is_not_a_file_in_use(iq_device, tmp_path,
                                                                         monkeypatch):
    from openexpress.device.storage import DeviceLost

    storage, _dev = iq_device
    drive = _drive(storage.root)
    delete = drive._delete

    def unplugged(path):
        drive.root.rename(tmp_path / "taken out")
        delete(path)

    monkeypatch.setattr(drive, "_delete", unplugged)
    with pytest.raises(DeviceLost):
        music.remove(drive, [KEPT], ["Music"])


def test_the_log_names_no_file_the_device_keeps(iq_device, monkeypatch, caplog):
    from openexpress.device.storage import DeviceError

    storage, _dev = iq_device
    path = "Music/AC: DC/Album/Don't Stop.mp3"
    drive = _drive(storage.root, files={path: b"x"})

    def refuses(real):
        raise DeviceError(f"Cannot delete {real}: could not delete object.")

    monkeypatch.setattr(drive, "_delete", refuses)
    with caplog.at_level("INFO", "openexpress.music"):
        assert len(music.remove(drive, [path], ["Music"]).kept) == 1
    assert "0 of 1 files removed" in caplog.text
    assert "Stop" not in caplog.text and "DC" not in caplog.text
