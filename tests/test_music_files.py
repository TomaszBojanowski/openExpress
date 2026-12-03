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
# On a USB drive the folders of the files removed (an album, an artist) that the removal left
# empty go too, never a folder of a kind, never one empty before, never one with anything in it;
# over MTP nothing but the files.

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


def test_over_mtp_no_folder_is_removed(iq_device, caplog):
    """A device over MTP (GioStorage, on made-up gvfs files) never removes a folder: the files
    go, every folder stays, even one left empty; its removal of a folder is Storage's refusal."""
    import logging

    from gio_fake import MtpFiles

    from openexpress.device.gio_storage import GioStorage
    from openexpress.device.storage import Storage

    assert GioStorage._rmdir is Storage._rmdir
    _storage, dev = iq_device
    folders = {"Music": None, "Music/Artist A": None, "Music/Artist A/Album B": None,
               "Music/Empty before": None}
    files = MtpFiles(folders | {"Music/Artist A/Album B/01 Song.mp3": b"a",
                                "Music/Artist A/Album B/02 Song.mp3": b"b"})
    try:
        mtp = GioStorage("mtp://Made_Up_Device/Internal")
        mtp.root = files.file()
        assert not mtp.mass_storage
        with caplog.at_level(logging.INFO, logger="openexpress.music"):
            removed = music.remove(mtp, ["Music/Artist A/Album B/01 Song.mp3",
                                         "Music/Artist A/Album B/02 Song.mp3"],
                                   music.kind_roots(dev))
    finally:
        files.clean()
    assert len(removed) == 2 and removed.folders == []
    assert files.tree == folders  # the files gone, every folder there
    assert files.calls.count("delete") == 2
    assert ("music: folders left as they are: openExpress removes empty folders only on a USB "
            "drive") in [r.getMessage() for r in caplog.records]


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
