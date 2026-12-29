"""How often the folder of the music is listed: on a watch with much music one listing takes most
of a minute. The page Music and the count of the page Device Status share one listing while
nothing changed; copying and removing list it once before, whatever the number of files. The
watch and its files are made up (gio_fake.MtpFiles)."""

import threading
import types
from pathlib import Path

import pytest
from fakes import RunNow, device_session, page_window, window, window_methods
from gio_fake import MtpFiles

from openexpress import history, music
from openexpress.device.storage import DeviceDisconnected, DeviceError, LocalStorage
from openexpress.device.xmldevice import parse

gio_storage = pytest.importorskip("openexpress.device.gio_storage")

CAPACITY = 8_000_000_000


def media(name, path):
    return (f"<DataType><Name>{name}</Name><File><Location><Path>{path}</Path>"
            "<FileExtension>MP3</FileExtension></Location>"
            "<TransferDirection>InputToUnit</TransferDirection></File></DataType>")


XML = ('<Device xmlns="http://www.garmin.com/xmlschemas/GarminDevice/v2"><Model>'
       "<PartNumber>006-B0000-00</PartNumber><SoftwareVersion>100</SoftwareVersion>"
       "<Description>Made-up Watch</Description></Model><Id>1</Id><MassStorageMode>"
       + media("MEDIA_TRACK", "Music") + media("MEDIA_PODCAST", "Podcasts")
       + "<DataType><Name>MEDIA_PLAYLIST</Name><File><Location><Path>Music</Path>"
       "<FileExtension>M3U8</FileExtension></Location>"
       "<TransferDirection>InputToUnit</TransferDirection></File></DataType>"
       "</MassStorageMode></Device>").encode()


class Watch(gio_storage.GioStorage):
    """A made-up watch over MTP that takes files: a copy is in its files at once, and the free
    space follows them."""

    def __init__(self, files):
        super().__init__("mtp://Made_Up_Device/Internal")
        self.files, self.root = files, files.file()
        self.gone = False
        self.sends = None  # called with the path before each copy

    def _fs_attr(self, attr):
        if self.gone:
            return None
        size = sum(len(self.files.contents(p)) for p, v in self.files.tree.items()
                   if v is not None)
        return CAPACITY - size if attr == "filesystem::free" else CAPACITY

    def _copy_local(self, local, real_path, progress, what):
        data = Path(local).read_bytes()
        self.files.tree[real_path] = data if self.sends is None else self.sends(real_path, data)

    def _mkdir(self, real_path):
        self.files.tree[real_path] = None

    def _list(self, real_path):
        if self.gone:
            raise DeviceDisconnected
        return super()._list(real_path)

    def listings(self, folder="Music") -> int:
        return sum(1 for _thread, path in self.files.listed if path == folder)


@pytest.fixture
def watch():
    files = MtpFiles({"GARMIN/GarminDevice.xml": XML, "Podcasts": None,
                      **{f"Music/Song {n:03}.mp3": 1000 + n for n in range(250)}})
    yield Watch(files)
    files.clean()


@pytest.fixture
def device():
    return parse(XML)


def page(device, storage) -> list[str]:
    """What the page Music reads, by the window's own reading."""
    win, _section = page_window("music")
    win.session = device_session(device=device, storage=storage)
    window_methods(win, ["load_music"])
    read = []
    win._load = lambda key, title, work, show: read.append(work())
    win.load_music()
    return [item.path for item in read[0][0]]


def new_tracks(tmp_path, count):
    tracks = []
    for n in range(count):
        local = tmp_path / f"New {n:02}.mp3"
        local.write_bytes(b"made up" * (n + 1))
        tracks.append(music.Track(local, "Made-up Artist", "Album", False, "track",
                                  local.stat().st_size))
    return tracks


def plan(tracks, device, storage):
    """As the window plans a copy (add_music)."""
    with storage.one_reading(music.kind_roots(device), anew=True):
        return music.plan_copy(tracks, device, storage)


# --- one listing for the two pages ------------------------------------------------------------


@pytest.mark.needs_display
def test_the_page_music_takes_the_listing_of_device_status(watch, device):
    history.storage_by_kind(device, watch)
    assert len(page(device, watch)) == 250
    assert watch.listings() == 1


@pytest.mark.needs_display
def test_device_status_takes_the_listing_of_the_page_music(watch, device):
    page(device, watch)
    kinds, _capacity, _free = history.storage_by_kind(device, watch)
    assert kinds["music"] == sum(1000 + n for n in range(250))
    assert watch.listings() == 1


@pytest.mark.needs_display
def test_a_count_stopped_after_the_music_leaves_its_whole_listing_to_the_page(watch, device):
    stop = threading.Event()
    whole = watch._list

    def then_stopped(real_path):
        entries = whole(real_path)
        if real_path == "Music":
            stop.set()
        return entries

    watch._list = then_stopped
    with pytest.raises(history.CountStopped):
        history.storage_by_kind(device, watch, stop)
    assert len(page(device, watch)) == 250
    assert watch.listings() == 1


@pytest.mark.needs_display
def test_what_another_program_copied_or_removed_meanwhile_is_listed_anew(watch, device):
    history.storage_by_kind(device, watch)
    watch.files.tree["Music/Copied elsewhere.mp3"] = 5000
    assert "Music/Copied elsewhere.mp3" in page(device, watch)
    del watch.files.tree["Music/Song 000.mp3"]
    assert "Music/Song 000.mp3" not in page(device, watch)


@pytest.mark.needs_display
def test_what_openexpress_wrote_is_listed_anew(watch, device):
    history.storage_by_kind(device, watch)
    watch.write("Music/Written.mp3", b"made up")
    assert "Music/Written.mp3" in page(device, watch)


@pytest.mark.needs_display
def test_a_listing_cut_short_as_the_device_went_is_never_used_again(watch, device):
    """A device unplugged during a listing may end it early, without an error."""
    whole = watch._list

    def cut_short(real_path):
        entries = whole(real_path)
        if real_path == "Music":
            watch.gone = True
            return entries[:100]
        return entries

    watch._list = cut_short
    with pytest.raises(DeviceDisconnected):
        history.storage_by_kind(device, watch)
    watch._list, watch.gone = whole, False
    assert len(page(device, watch)) == 250


def test_a_listing_cut_short_in_the_last_folder_is_not_used_again_either(watch, device):
    with watch.one_reading(["Music"]):
        watch.listdir("Music")
        watch.gone = True
    watch.gone = False
    with watch.one_reading(["Music"]):
        watch.listdir("Music")
    assert watch.listings() == 2


def test_only_the_folders_of_the_media_are_kept(watch):
    for _reading in range(2):
        with watch.one_reading(["Music"]):
            watch.listdir("GARMIN")
            watch.listdir("Music")
    assert (watch.listings("GARMIN"), watch.listings("Music")) == (2, 1)


def test_a_device_that_does_not_tell_its_free_space_is_listed_each_time(watch, monkeypatch):
    monkeypatch.setattr(watch, "_fs_attr", lambda attr: None)
    for _reading in range(2):
        with watch.one_reading(["Music"]):
            watch.listdir("Music")
    assert watch.listings() == 2


def test_a_device_gone_during_a_reading_is_asked_nothing_more(watch, monkeypatch):
    gone_when_asked, tells = [], watch._fs_attr

    def asked(attr):
        gone_when_asked.append(watch.gone)
        return tells(attr)

    monkeypatch.setattr(watch, "_fs_attr", asked)
    with pytest.raises(DeviceDisconnected), watch.one_reading(["Music"]):
        watch.gone = True
        watch.listdir("Music")
    assert gone_when_asked == [False]


# --- copying ----------------------------------------------------------------------------------


@pytest.fixture
def renamed(watch, device, tmp_path):
    """A song of this computer that is on the watch, listed there, then renamed by another
    program: the free space tells nothing of it."""
    local = tmp_path / "Made up.mp3"
    local.write_bytes(b"made up")
    (dest,) = music.plan_copy(music.scan([local], device), device, watch).dests
    watch.files.tree[dest] = local.read_bytes()
    history.storage_by_kind(device, watch)
    watch.files.tree["Music/Renamed.mp3"] = watch.files.tree.pop(dest)
    return local


@pytest.mark.needs_display
def test_the_window_plans_a_copy_by_what_is_there_now(watch, device, renamed, in_the_window):
    questions = []
    in_the_window("confirm", lambda win, key, heading, *_a, **_kw: questions.append(heading))
    win = window(session=device_session(device=device, storage=watch), run_task=RunNow(),
                 toast=questions.append)
    window_methods(win, ["add_music", "_copy_summary"])
    win.add_music([renamed], "track")
    assert questions == ["Copy 1 File?"]


def test_the_command_line_plans_a_copy_by_what_is_there_now(watch, device, renamed, add):
    assert add(renamed) == 0
    assert any(path.endswith("/Made up.mp3") for path in watch.files.tree)


def test_a_playlist_is_planned_by_what_is_there_now(watch, device, renamed):
    m3u = renamed.with_suffix(".m3u8")
    m3u.write_text("Made up.mp3\n")
    assert len(music.plan_playlist(m3u, device, watch).copy.to_copy) == 1


@pytest.mark.parametrize("count", [1, 10])
def test_the_music_is_listed_once_before_a_copy_of_any_number_of_files(watch, device, tmp_path,
                                                                       count):
    tracks = new_tracks(tmp_path, count)
    written = music.copy(plan(tracks, device, watch), watch)
    assert len(written) == count
    assert watch.listings() == 1
    for track in tracks:
        there = watch.files.tree[f"Music/Made-up Artist/Album/{track.local.name}"]
        assert there == track.local.read_bytes()


@pytest.mark.needs_display
def test_the_page_after_a_copy_lists_the_music_once_more(watch, device, tmp_path):
    music.copy(plan(new_tracks(tmp_path, 3), device, watch), watch)
    assert len(page(device, watch)) == 253
    assert watch.listings() == 2


def test_a_playlist_is_added_with_one_listing(watch, device, tmp_path):
    new_tracks(tmp_path, 3)
    m3u = tmp_path / "Made up.m3u8"
    m3u.write_text("New 00.mp3\nNew 01.mp3\nNew 02.mp3\n")
    music.add_playlist(music.plan_playlist(m3u, device, watch), device, watch)
    assert watch.files.tree["Music/Made up.m3u8"].count(b"\n") == 3
    assert watch.listings() == 1


def test_a_copy_goes_into_the_folder_the_device_has_in_other_letters(watch, device, tmp_path):
    watch.files.tree["Music/MADE-UP ARTIST/Old.mp3"] = 10
    music.copy(plan(new_tracks(tmp_path, 2), device, watch), watch)
    assert "Music/MADE-UP ARTIST/Album/New 01.mp3" in watch.files.tree
    assert not watch.files.is_folder("Music/Made-up Artist")


def test_a_folder_put_under_the_name_of_a_file_by_another_thread_is_seen(watch, device, tmp_path):
    """A change from outside the copy: what was listed before is not gone by any more."""
    copy = plan(new_tracks(tmp_path, 2), device, watch)

    def sends(path, data):
        if path.endswith("New 00.mp3"):
            worker = threading.Thread(
                target=watch.make_dir, args=("Music/Made-up Artist/Album/New 01.mp3",))
            worker.start()
            worker.join()
        return data

    watch.sends = sends
    with pytest.raises(DeviceError, match="it is a directory"):
        music.copy(copy, watch)


def test_a_file_of_the_wrong_size_is_deleted_and_the_music_listed_anew(watch, device, tmp_path):
    copy = plan(new_tracks(tmp_path, 3), device, watch)
    watch.sends = lambda path, data: data[:-1] if path.endswith("New 01.mp3") else data
    with pytest.raises(music.MusicError):
        music.copy(copy, watch)
    folder = "Music/Made-up Artist/Album/"
    assert [p for p in watch.files.tree if p.startswith(folder)] == [folder + "New 00.mp3"]
    before = watch.listings()
    with watch.one_reading(["Music"]):
        watch.listdir("Music")
    assert watch.listings() == before + 1


def test_a_copy_that_fails_leaves_nothing_taken_for_known(watch, device, tmp_path):
    copy = plan(new_tracks(tmp_path, 2), device, watch)

    def refused(path, data):
        raise DeviceError("made-up refusal")

    watch.sends = refused
    with watch.one_writing():
        with pytest.raises(DeviceError):
            music.copy(copy, watch)
        before = watch.listings()
        watch.listdir("Music")
        assert watch.listings() == before + 1


def test_a_device_unplugged_during_a_copy_ends_it(watch, device, tmp_path):
    copy = plan(new_tracks(tmp_path, 3), device, watch)

    def unplugged(path, data):
        watch.gone = True
        raise DeviceDisconnected

    watch.sends = unplugged
    with pytest.raises(DeviceDisconnected):
        music.copy(copy, watch)
    watch.gone = False
    with watch.one_reading(["Music"]):
        watch.listdir("Music")
    assert watch.listings() == 2


def test_a_size_the_device_tells_wrong_of_one_file_is_looked_up_in_its_folder(watch, device,
                                                                              tmp_path):
    """The file alone may be told as it was before; its folder decides before it is deleted."""
    asked = watch._query

    def stale(real_path, attributes, flags):
        return None if real_path.endswith("New 00.mp3") else asked(real_path, attributes, flags)

    watch._query = stale
    assert len(music.copy(plan(new_tracks(tmp_path, 1), device, watch), watch)) == 1
    # Once as the folder was made, once for the size.
    assert (watch.listings(), watch.listings("Music/Made-up Artist/Album")) == (1, 2)


# --- removing ---------------------------------------------------------------------------------


@pytest.mark.parametrize("count", [1, 10])
def test_the_music_is_listed_once_before_a_removal_of_any_number_of_files(watch, device, count):
    paths = [f"Music/Song {n:03}.mp3" for n in range(count)]
    assert music.remove(watch, paths, music.kind_roots(device)) == paths
    assert len([p for p in watch.files.tree if p.startswith("Music/")]) == 250 - count
    assert watch.listings() == 1


def test_a_removal_lists_what_is_there_now_not_what_the_page_showed(watch, device):
    with watch.one_reading(["Music"]):
        watch.listdir("Music")
    music.remove(watch, ["Music/Song 001.mp3"], ["Music"])
    assert watch.listings() == 2


def test_an_album_that_got_another_file_during_the_removal_stays(watch, device):
    folder = "Music/Made-up Artist/Album"
    watch.files.tree[f"{folder}/One.mp3"] = 10
    delete = watch._delete

    def then_another(real_path):
        delete(real_path)
        if real_path.endswith("One.mp3"):
            watch.files.tree[f"{folder}/From elsewhere.mp3"] = 10

    watch._delete = then_another
    removed = music.remove(watch, [f"{folder}/One.mp3"], music.kind_roots(device))
    assert (removed, removed.folders) == ([f"{folder}/One.mp3"], [])
    assert f"{folder}/From elsewhere.mp3" in watch.files.tree


def test_a_folder_on_this_computer_is_copied_to_and_removed_from_alike(tmp_path, device):
    (tmp_path / "watch" / "Music").mkdir(parents=True)
    (tmp_path / "local").mkdir()
    st = LocalStorage(tmp_path / "watch")
    tracks = new_tracks(tmp_path / "local", 2)
    written = music.copy(plan(tracks, device, st), st)
    assert [(st.root / p).read_bytes() for p in written] == [
        t.local.read_bytes() for t in tracks]
    removed = music.remove(st, written, music.kind_roots(device))
    assert removed.folders == ["Music/Made-up Artist/Album", "Music/Made-up Artist"]
    assert list((st.root / "Music").iterdir()) == []


@pytest.fixture
def add(watch, device, monkeypatch):
    """`openexpress music add PATH --apply` on the watch; `playlist`: with --playlist."""
    from openexpress import cli

    monkeypatch.setattr(cli, "open_device", lambda args: (watch, device))
    return lambda path, playlist=None: cli.cmd_music(types.SimpleNamespace(
        music_cmd="add", paths=[str(path)], convert=False, kind=None, playlist=playlist,
        verbose=False, apply=True))


@pytest.mark.parametrize("playlist", [None, "Made up"])
def test_the_command_line_copies_with_one_listing(watch, tmp_path, add, playlist):
    new_tracks(tmp_path, 3)
    assert add(tmp_path, playlist) == 0
    assert watch.listings() == 1
    assert ("Music/Made up.m3u8" in watch.files.tree) == bool(playlist)
